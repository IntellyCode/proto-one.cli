import asyncio
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import ClauseStarted, Lane, PlaybackChanged
from jarvis.speech.clause_state import ClauseState

SAMPLE_RATE = 24_000
LANE_ORDER: tuple[Lane, ...] = ("bridge", "answer")
PROGRESS_KEPT = 1024
RAMP = 48
FADE_IN = np.linspace(0.0, 1.0, RAMP, endpoint=False, dtype=np.float32)
FADE_OUT = np.linspace(1.0, 0.0, RAMP, dtype=np.float32)
OPEN_PROGRESS = 0.95

Notice = tuple[str, str | None, str, float, float | None]


class AudioPlayer:
    """Two-lane playback through one 24 kHz mono float32 output stream.

    Each lane is a FIFO of clauses. The stream callback plays one clause to its end before it
    picks the next, taking the head of the bridge lane first and the head of the answer lane
    when the bridge lane is empty. A clause whose remaining audio is still being synthesised
    plays silence until more samples or its final marker arrive. The progress of the most
    recently seen clauses, at most `PROGRESS_KEPT`, is kept as the fraction played, and an ended
    clause's entry reads 1.0 until the cap evicts it. A sealed clause reads its played samples
    over its received samples. An unsealed clause reads its played samples over its received
    samples, at most `OPEN_PROGRESS`. `progress()` and `states()` report the same value for a
    clause at every instant. A finished clause reads 1.0.

    A clause starts playing once it holds the larger of `lead` and `2 * RAMP` samples, or its
    final marker. Its first `RAMP` samples fade in and its last `RAMP` samples fade out, across
    as many chunks as those samples span. A playing clause keeps its last `RAMP` samples in
    reserve; when nothing more is queued it plays the reserve as a fade-out and waits until it
    holds the larger of `lead` and `2 * RAMP` samples, or its final marker. It then fades back
    in over its next `RAMP` samples, across as many chunks as those samples span. A fade-out
    that has begun plays to its end before the clause plays on, and a final marker's end ramp
    covers the samples queued after it. `starved()` names the clauses that wait for more audio
    after a fade-out, and `states()` reports each tracked clause's fraction played, its seconds
    played, whether its final marker arrived and whether it has played every sample.
    `enqueue_silence()` adds a segment that belongs to no clause: it plays zeros and appears in
    no clause's samples, progress, states or events. `idle_since()` reports the seconds a lane
    has held nothing to play: no clause, no silence segment.

    The callback hands one batch of notices per block to the loop thread, which logs the start
    and end of each clause with its utterance id and publishes `PlaybackChanged`: `playing` when
    the first non-zero samples of a playback run reach the device, idle when both lanes and
    every utterance opened with `begin_utterance` have drained. A clause start publishes
    `ClauseStarted` with the text given to `label` and, when the clause's final marker has
    arrived, its audio length.
    """

    def __init__(
        self,
        device: str | int | None,
        blocksize: int,
        bus: EventBus,
        loop: asyncio.AbstractEventLoop,
        stream_factory: Callable[..., Any] = sounddevice.OutputStream,
        *,
        lead: int,
    ):
        self._lead = lead
        self._bus = bus
        self._loop = loop
        self._lock = threading.Lock()
        self._lanes: dict[Lane, deque[tuple[str | None, np.ndarray | None]]] = {
            lane: deque() for lane in LANE_ORDER
        }
        self._current: tuple[Lane, str] | None = None
        self._utterances: dict[str, str] = {}
        self._started: set[str] = set()
        self._sealed: set[str] = set()
        self._starved: set[str] = set()
        self._texts: dict[str, str] = {}
        self._open: set[str] = set()
        self._playing: str | None = None
        self._received: dict[str, int] = {}
        self._played: dict[str, int] = {}
        self._progress: dict[str, float] = {}
        self._queued: dict[str, int] = {}
        self._fading: dict[str, int] = {}
        self._idle_from: dict[Lane, float | None] = {lane: None for lane in LANE_ORDER}
        self._cue = np.zeros(0, np.float32)
        self._cue_at = 0
        self._stream = stream_factory(
            samplerate=SAMPLE_RATE,
            blocksize=blocksize,
            device=device,
            channels=1,
            dtype="float32",
            callback=self._callback,
        )
        try:
            self._stream.start()
        except BaseException:
            self._stream.close()
            raise

    def play_cue(self, samples: np.ndarray):
        """Mixes 24 kHz float32 mono samples into the output from the next block.

        A cue stays outside the lanes: it leaves `active()`, the progress of clauses and the
        events of playback untouched, and a cue that is still sounding gives way to a new one.
        A callback whose `time_info` has a `cue` attribute sets it to the cue samples it mixed into
        the block, zeros elsewhere, for a block that holds cue samples.
        """
        with self._lock:
            self._cue = samples
            self._cue_at = 0

    def begin_utterance(self, utterance_id: str):
        """Keeps playback from reporting idle between the clauses of an utterance."""
        with self._lock:
            self._open.add(utterance_id)

    def end_utterance(self, utterance_id: str):
        """Releases an utterance; playback reports idle once the lanes have drained."""
        with self._lock:
            self._open.discard(utterance_id)

    def label(self, clause_id: str, text: str):
        """Records the text of a clause for its `ClauseStarted` event."""
        with self._lock:
            self._texts[clause_id] = text
            if len(self._texts) > PROGRESS_KEPT:
                del self._texts[next(iter(self._texts))]

    def enqueue(
        self, lane: Lane, clause_id: str, utterance_id: str, samples: np.ndarray, final: bool
    ) -> None:
        """Appends samples of a clause to a lane.

        Args:
            lane: The lane that plays the clause.
            clause_id: The clause the samples belong to.
            utterance_id: The utterance the clause belongs to.
            samples: 24 kHz float32 mono samples, possibly empty.
            final: Whether these are the last samples of the clause.
        """
        with self._lock:
            if clause_id not in self._received:
                self._utterances[clause_id] = utterance_id
                self._received[clause_id] = 0
                self._played[clause_id] = 0
                self._progress[clause_id] = 0.0
                self._queued[clause_id] = 0
                if len(self._progress) > PROGRESS_KEPT:
                    del self._progress[next(iter(self._progress))]
            if len(samples):
                done = self._received[clause_id]
                if done < RAMP:
                    k = min(RAMP - done, len(samples))
                    samples = samples.copy()
                    samples[:k] *= FADE_IN[done : done + k]
                self._lanes[lane].append((clause_id, samples))
                self._received[clause_id] += len(samples)
                self._queued[clause_id] += len(samples)
            if final:
                queue = self._lanes[lane]
                span = min(RAMP, self._queued[clause_id] - self._fading.get(clause_id, 0))
                floor = RAMP - span
                remaining = RAMP
                index = len(queue) - 1
                while remaining > floor and index >= 0:
                    owner, item = queue[index]
                    if owner != clause_id or item is None:
                        break
                    k = min(remaining - floor, len(item))
                    faded = item.copy()
                    faded[len(item) - k :] *= FADE_OUT[remaining - k : remaining]
                    queue[index] = (clause_id, faded)
                    remaining -= k
                    index -= 1
                self._sealed.add(clause_id)
                queue.append((clause_id, None))
            logger.debug(
                "Samples enqueued: clause={} utt={} lane={} samples={} final={} depth={}",
                clause_id,
                utterance_id,
                lane,
                len(samples),
                final,
                len(self._lanes[lane]),
            )

    def enqueue_silence(self, lane: Lane, samples: np.ndarray) -> None:
        """Appends silence to a lane as a segment that belongs to no clause.

        Args:
            lane: The lane that plays the silence.
            samples: 24 kHz float32 zeros.
        """
        with self._lock:
            self._lanes[lane].append((None, samples))

    def stop(self) -> dict[str, ClauseState]:
        """Empties both lanes and returns the state of each tracked clause at that instant.

        Returns:
            The value `states()` reports, keyed by clause id, read under the same lock that
            empties the lanes.
        """
        with self._lock:
            states = {clause_id: self._state(clause_id) for clause_id in self._progress}
            for queue in self._lanes.values():
                queue.clear()
            self._current = None
            self._received.clear()
            self._played.clear()
            self._progress.clear()
            self._utterances.clear()
            self._started.clear()
            self._sealed.clear()
            self._starved.clear()
            self._queued.clear()
            self._fading.clear()
            self._open.clear()
            if self._playing is not None:
                self._announce([("idle", None, self._playing, time.time(), None)])
                self._playing = None
            return states

    def idle_since(self, lane: Lane) -> float:
        """Returns the seconds `lane` has held nothing to play, 0.0 while it holds audio."""
        with self._lock:
            idle_from = self._idle_from[lane]
            return 0.0 if idle_from is None else time.monotonic() - idle_from

    def active(self) -> bool:
        """Returns whether a clause is playing or waiting in either lane."""
        with self._lock:
            return self._current is not None or any(self._lanes.values())

    def progress(self) -> dict[str, float]:
        """Returns the fraction played of each tracked clause, keyed by clause id."""
        with self._lock:
            return {
                clause_id: self._fraction(clause_id) if clause_id in self._played else value
                for clause_id, value in self._progress.items()
            }

    def starved(self) -> set[str]:
        """Returns the clauses that ran dry and wait for more audio."""
        with self._lock:
            return set(self._starved)

    def states(self) -> dict[str, ClauseState]:
        """Returns the state of each tracked clause, keyed by clause id."""
        with self._lock:
            return {clause_id: self._state(clause_id) for clause_id in self._progress}

    def close(self) -> None:
        """Closes the output stream."""
        self._stream.close()

    def _announce(self, notices: list[Notice]):
        self._loop.call_soon_threadsafe(self._deliver, notices)

    def _deliver(self, notices: list[Notice]):
        for kind, clause_id, utterance_id, ts, seconds in notices:
            if kind == "start":
                logger.debug("Clause started: clause={} utt={}", clause_id, utterance_id)
                self._bus.publish(
                    ClauseStarted(
                        ts=ts,
                        utterance_id=utterance_id,
                        clause_id=clause_id,
                        text=self._texts.get(clause_id, ""),
                        seconds=seconds,
                    )
                )
            elif kind == "end":
                logger.debug("Clause ended: clause={} utt={}", clause_id, utterance_id)
            else:
                playing = kind == "playing"
                logger.debug("Playback changed: state={} utt={}", kind, utterance_id)
                self._bus.publish(
                    PlaybackChanged(ts=ts, playing=playing, utterance_id=utterance_id)
                )

    def _callback(self, outdata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        notices: list[Notice] = []
        with self._lock:
            filled = 0
            while filled < frames:
                lane = self._current[0] if self._current else self._next_lane()
                if lane is None or not self._lanes[lane]:
                    break
                queue = self._lanes[lane]
                clause_id, samples = queue[0]
                if clause_id is None:
                    block = self._take(queue, None, frames - filled)
                    outdata[filled : filled + len(block), 0] = block
                    filled += len(block)
                    continue
                utterance_id = self._utterances[clause_id]
                if samples is None:
                    queue.popleft()
                    self._progress[clause_id] = 1.0
                    del self._received[clause_id], self._played[clause_id]
                    del self._utterances[clause_id]
                    self._started.discard(clause_id)
                    self._sealed.discard(clause_id)
                    self._starved.discard(clause_id)
                    self._queued.pop(clause_id, None)
                    self._current = None
                    notices.append(("end", clause_id, utterance_id, time.time(), None))
                    continue
                waiting = clause_id not in self._started or clause_id in self._starved
                if waiting and not self._ready(clause_id):
                    break
                self._current = (lane, clause_id)
                unsealed = clause_id not in self._sealed
                room = self._queued[clause_id] - RAMP if unsealed else len(samples)
                ran_dry = False
                if clause_id in self._fading or (unsealed and room <= 0):
                    left = self._fading.get(clause_id, self._queued[clause_id])
                    block = self._take(queue, clause_id, min(left, frames - filled))
                    start = RAMP - left
                    block *= FADE_OUT[start : start + len(block)]
                    self._queued[clause_id] -= len(block)
                    left -= len(block)
                    ran_dry = left == 0
                    if ran_dry:
                        self._fading.pop(clause_id, None)
                    else:
                        self._fading[clause_id] = left
                else:
                    if clause_id in self._starved:
                        limit = self._queued[clause_id] - (RAMP if unsealed else 0)
                    else:
                        limit = min(len(samples), room)
                    block = self._take(queue, clause_id, min(frames - filled, limit))
                    self._queued[clause_id] -= len(block)
                    if clause_id in self._starved:
                        k = min(RAMP, len(block))
                        block[:k] *= FADE_IN[:k]
                        self._starved.discard(clause_id)
                outdata[filled : filled + len(block), 0] = block
                filled += len(block)
                if clause_id not in self._started:
                    self._started.add(clause_id)
                    seconds = self._received[clause_id] / SAMPLE_RATE
                    sealed = clause_id in self._sealed
                    notices.append(
                        (
                            "start",
                            clause_id,
                            utterance_id,
                            time.time(),
                            seconds if sealed else None,
                        )
                    )
                if self._playing is None and block.any():
                    self._playing = utterance_id
                    notices.append(("playing", None, utterance_id, time.time(), None))
                self._played[clause_id] += len(block)
                self._progress[clause_id] = self._fraction(clause_id)
                if ran_dry:
                    self._starved.add(clause_id)
                    break
            outdata[filled:] = 0
            if self._cue_at < len(self._cue):
                cue = self._cue[self._cue_at : self._cue_at + frames]
                outdata[: len(cue), 0] = np.clip(outdata[: len(cue), 0] + cue, -1.0, 1.0)
                self._cue_at += len(cue)
                if hasattr(time_info, "cue"):
                    mixed = np.zeros(frames, np.float32)
                    mixed[: len(cue)] = cue
                    time_info.cue = mixed
            now = time.monotonic()
            for lane in LANE_ORDER:
                busy = bool(self._lanes[lane]) or (
                    self._current is not None and self._current[0] == lane
                )
                self._idle_from[lane] = (
                    None if busy else (self._idle_from[lane] or now)
                )
            drained = filled == 0 and self._current is None and not self._open
            if drained and self._playing is not None and not any(self._lanes.values()):
                notices.append(("idle", None, self._playing, time.time(), None))
                self._playing = None
        if notices:
            self._announce(notices)

    def _fraction(self, clause_id: str) -> float:
        played = self._played[clause_id]
        if not played:
            return 0.0
        fraction = played / self._received[clause_id]
        return fraction if clause_id in self._sealed else min(fraction, OPEN_PROGRESS)

    def _state(self, clause_id: str) -> ClauseState:
        if clause_id not in self._played:
            return ClauseState(1.0, True, True)
        sealed = clause_id in self._sealed
        if sealed and self._played[clause_id] == self._received[clause_id]:
            return ClauseState(1.0, True, True)
        played_s = self._played[clause_id] / SAMPLE_RATE
        return ClauseState(self._fraction(clause_id), sealed, False, played_s)

    def _ready(self, clause_id: str) -> bool:
        return clause_id in self._sealed or self._queued[clause_id] >= max(self._lead, 2 * RAMP)

    def _take(
        self,
        queue: deque[tuple[str | None, np.ndarray | None]],
        clause_id: str | None,
        limit: int,
    ) -> np.ndarray:
        parts: list[np.ndarray] = []
        taken = 0
        while taken < limit and queue and queue[0][0] == clause_id and queue[0][1] is not None:
            samples = queue[0][1]
            n = min(limit - taken, len(samples))
            parts.append(samples[:n])
            taken += n
            if n == len(samples):
                queue.popleft()
            else:
                queue[0] = (clause_id, samples[n:])
        if not parts:
            return np.zeros(0, np.float32)
        return np.concatenate(parts)

    def _next_lane(self) -> Lane | None:
        return next((lane for lane in LANE_ORDER if self._lanes[lane]), None)

