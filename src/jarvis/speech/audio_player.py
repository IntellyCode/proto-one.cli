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

SAMPLE_RATE = 24_000
LANE_ORDER: tuple[Lane, ...] = ("bridge", "answer")
PROGRESS_KEPT = 1024

Notice = tuple[str, str | None, str, float, float | None]


class AudioPlayer:
    """Two-lane playback through one 24 kHz mono float32 output stream.

    Each lane is a FIFO of clauses. The stream callback plays one clause to its end before it
    picks the next, taking the head of the bridge lane first and the head of the answer lane
    when the bridge lane is empty. A clause whose remaining audio is still being synthesised
    plays silence until more samples or its final marker arrive. Progress of the last
    `PROGRESS_KEPT` clauses is kept as the fraction of their received samples that reached the
    callback; a finished clause reads 1.0.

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
    ):
        self._bus = bus
        self._loop = loop
        self._lock = threading.Lock()
        self._lanes: dict[Lane, deque[tuple[str, np.ndarray | None]]] = {
            lane: deque() for lane in LANE_ORDER
        }
        self._current: tuple[Lane, str] | None = None
        self._utterances: dict[str, str] = {}
        self._started: set[str] = set()
        self._sealed: set[str] = set()
        self._texts: dict[str, str] = {}
        self._open: set[str] = set()
        self._playing: str | None = None
        self._received: dict[str, int] = {}
        self._played: dict[str, int] = {}
        self._progress: dict[str, float] = {}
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
                if len(self._progress) > PROGRESS_KEPT:
                    del self._progress[next(iter(self._progress))]
            if len(samples):
                self._lanes[lane].append((clause_id, samples))
                self._received[clause_id] += len(samples)
            if final:
                self._sealed.add(clause_id)
                self._lanes[lane].append((clause_id, None))

    def stop(self) -> tuple[str, float] | None:
        """Empties both lanes and returns the clause id and fraction played of the cut clause.

        Returns:
            The clause that was playing and its fraction played, or None when both lanes were
            idle.
        """
        with self._lock:
            cut = None
            if self._current is not None:
                clause_id = self._current[1]
                cut = (clause_id, self._progress[clause_id])
            for queue in self._lanes.values():
                queue.clear()
            self._current = None
            self._received.clear()
            self._played.clear()
            self._progress.clear()
            self._utterances.clear()
            self._started.clear()
            self._sealed.clear()
            self._open.clear()
            if self._playing is not None:
                self._announce([("idle", None, self._playing, time.time(), None)])
                self._playing = None
            return cut

    def active(self) -> bool:
        """Returns whether a clause is playing or waiting in either lane."""
        with self._lock:
            return self._current is not None or any(self._lanes.values())

    def progress(self) -> dict[str, float]:
        """Returns the fraction played of each tracked clause, keyed by clause id."""
        with self._lock:
            return dict(self._progress)

    def close(self) -> None:
        """Closes the output stream."""
        self._stream.close()

    def _announce(self, notices: list[Notice]):
        self._loop.call_soon_threadsafe(self._deliver, notices)

    def _deliver(self, notices: list[Notice]):
        for kind, clause_id, utterance_id, ts, seconds in notices:
            if kind == "start":
                logger.info("Clause {} of utterance {} started", clause_id, utterance_id)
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
                logger.info("Clause {} of utterance {} ended", clause_id, utterance_id)
            else:
                playing = kind == "playing"
                logger.info("Playback {} for utterance {}", kind, utterance_id)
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
                utterance_id = self._utterances[clause_id]
                if samples is None:
                    queue.popleft()
                    self._progress[clause_id] = 1.0
                    del self._received[clause_id], self._played[clause_id]
                    del self._utterances[clause_id]
                    self._started.discard(clause_id)
                    self._sealed.discard(clause_id)
                    self._current = None
                    notices.append(("end", clause_id, utterance_id, time.time(), None))
                    continue
                self._current = (lane, clause_id)
                n = min(frames - filled, len(samples))
                outdata[filled : filled + n, 0] = samples[:n]
                filled += n
                if clause_id not in self._started:
                    self._started.add(clause_id)
                    seconds = self._received[clause_id] / SAMPLE_RATE
                    sealed = clause_id in self._sealed
                    notices.append(
                        ("start", clause_id, utterance_id, time.time(), seconds if sealed else None)
                    )
                if self._playing is None and samples[:n].any():
                    self._playing = utterance_id
                    notices.append(("playing", None, utterance_id, time.time(), None))
                if n == len(samples):
                    queue.popleft()
                else:
                    queue[0] = (clause_id, samples[n:])
                self._played[clause_id] += n
                self._progress[clause_id] = self._played[clause_id] / self._received[clause_id]
            outdata[filled:] = 0
            drained = filled == 0 and self._current is None and not self._open
            if drained and self._playing is not None and not any(self._lanes.values()):
                notices.append(("idle", None, self._playing, time.time(), None))
                self._playing = None
        if notices:
            self._announce(notices)

    def _next_lane(self) -> Lane | None:
        return next((lane for lane in LANE_ORDER if self._lanes[lane]), None)
