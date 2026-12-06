import asyncio
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import numpy as np
import sounddevice
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.speech_config import SpeechConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import Lane, PlaybackCut, SpokenClause, SpokenResult
from jarvis.speech.audio_player import SAMPLE_RATE, AudioPlayer
from jarvis.speech.clause_state import UNPLAYED, ClauseState
from jarvis.speech.joined_text import joined_text
from jarvis.speech.pocket_tts_engine import PocketTtsEngine
from jarvis.speech.qwen_tts_engine import QwenTtsEngine
from jarvis.speech.utterance_cut import utterance_cut

ENGINES: dict[str, Callable[[TtsConfig], PocketTtsEngine | QwenTtsEngine]] = {
    "pocket": lambda config: PocketTtsEngine(config.voice, config.frames_after_eos),
    "qwen": QwenTtsEngine,
}
SYSTEMS = {"pocket": "pocket_tts", "qwen": "qwen_tts"}
VOLUMES_DB: dict[str, Callable[[TtsConfig], float]] = {
    "pocket": lambda config: config.pocket_volume_db,
    "qwen": lambda config: config.qwen_volume_db,
}
LEADS_MS: dict[str, Callable[[TtsConfig], int]] = {
    "pocket": lambda config: 0,
    "qwen": lambda config: config.qwen_lead_ms,
}
CHARS_PER_S: dict[str, Callable[[SpeechConfig], float]] = {
    "pocket": lambda speech: speech.pocket_chars_per_s,
    "qwen": lambda speech: speech.qwen_chars_per_s,
}
POLL_S = 0.005
EMPTY = np.zeros(0, np.float32)


class SpeechOutput:
    """Streamed clauses to speech on the bridge and answer lanes; implements `SpeechOutputPort`.

    `say()` queues each clause, and the poll of `say()` hands the queue to the tts thread whenever
    no synthesis runs: one engine call per group, the first clause of an utterance alone, then
    the queued clauses of its lane up to the next paragraph break, a blank line in the written
    text, and of one `speak` call. The engine is named by `tts.engine`, Pocket TTS or Qwen3-TTS,
    in the voice `tts.voice`, and feeds the chunks of a group into its clause of the player; a
    group's clause text joins its clauses with spaces. Before a group that follows a paragraph
    break, the player plays a silence drawn from a normal distribution with
    `speech.paragraph_pause_s` and `speech.paragraph_pause_sd_s`, clipped to two standard
    deviations around the mean, less the time the lane has already been idle; the silence belongs
    to no clause. `unplayed_s()` is the audio still to play, estimated from the characters of
    every clause not yet played.
    Every chunk the engine yields is scaled by the engine's volume,
    `tts.pocket_volume_db` or `tts.qwen_volume_db` decibels, and clipped to [-1, 1] on the tts
    thread before it enters its lane. Every clause in flight shares one stop event; `stop()` sets
    it, empties both lanes and starts a fresh event for later utterances. The player publishes
    `PlaybackChanged` on `bus`; an utterance stays open to the player from `say()` until every
    clause has played. `SYSTEMS` names the startup system of each engine. The player buffers
    `tts.qwen_lead_ms` of a Qwen clause before it plays and after it runs dry, and starts and
    resumes a Pocket clause on its first samples. `keep()` renders a text once and stores its
    samples; a group of that text plays them in place of an engine call. `play_cue()` mixes a
    short sound into the same stream without a lane, so `is_playing()` and the playback events
    ignore it; before `start()` and after `close()` it plays nothing.
    """

    def __init__(
        self,
        config: TtsConfig,
        speech: SpeechConfig,
        bus: EventBus,
        stream_factory: Callable[..., Any] = sounddevice.OutputStream,
    ):
        self._config = config
        self._speech = speech
        self._rng = np.random.default_rng()
        self._bus = bus
        self._stream_factory = stream_factory
        self._engine = ENGINES[config.engine](config)
        self._gain = 10 ** (VOLUMES_DB[config.engine](config) / 20)
        self._chars_per_s = CHARS_PER_S[config.engine](speech)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._texts: dict[str, list[str]] = {}
        self._written: dict[str, list[str]] = {}
        self._speech_ids: dict[str, list[str | None]] = {}
        self._clauses: dict[str, tuple[str, int]] = {}
        self._jobs: dict[str, list[Future[None]]] = {}
        self._cuts: dict[str, PlaybackCut] = {}
        self._finished: set[str] = set()
        self._feeds: dict[str, asyncio.Task[None]] = {}
        self._pending: dict[str, list[SpokenClause]] = {}
        self._after_break: dict[str, bool] = {}
        self._sounded: set[str] = set()
        self._clips: dict[str, list[np.ndarray]] = {}
        self._player: AudioPlayer | None = None
        self._ready = asyncio.Event()

    async def start(self) -> None:
        """Loads the engine on the tts thread, then opens the output stream."""
        await asyncio.get_running_loop().run_in_executor(self._executor, self._load)
        self._player = AudioPlayer(
            self._config.output_device,
            self._config.blocksize,
            self._bus,
            asyncio.get_running_loop(),
            self._stream_factory,
            lead=round(LEADS_MS[self._config.engine](self._config) * SAMPLE_RATE / 1000),
        )
        self._ready.set()

    async def close(self) -> None:
        """Stops playback, waits for the tts thread to finish and closes the output stream.

        Each of the three steps runs whatever the state of the others, and a second call finds
        everything closed.
        """
        try:
            if self._player is not None:
                self.stop()
        finally:
            try:
                await asyncio.to_thread(self._executor.shutdown)
            finally:
                player, self._player = self._player, None
                if player is not None:
                    player.close()

    async def keep(self, text: str) -> None:
        """Renders `text` on the tts thread and keeps the clip under that text.

        A group whose text equals `text` plays the clip and makes no engine call.
        """
        await self._ready.wait()
        text = text.strip()
        self._clips[text] = await asyncio.get_running_loop().run_in_executor(
            self._executor, self._render, text
        )

    async def say(self, clauses: AsyncIterator[SpokenClause], utterance_id: str) -> SpokenResult:
        """Speaks the clauses on their lanes.

        Returns once every clause has played or `stop()` has cut the utterance. After a stop
        the remaining clauses are consumed and discarded in the background. An error of the
        engine or of the clause feed, or a cancel of this call, stops the audio, ends the utterance
        and propagates.

        Args:
            clauses: The clauses of one turn, in spoken order.
            utterance_id: Identifies the utterance in a result and in a playback cut.

        Returns:
            The spoken text, the time of the first audio block and the cut when stopped.
        """
        await self._ready.wait()
        stop = self._stop_event
        self._open(utterance_id)
        self._player.begin_utterance(utterance_id)
        feed = asyncio.create_task(self._feed(clauses, utterance_id, stop))
        self._feeds[utterance_id] = feed
        feed.add_done_callback(lambda _: self._feeds.pop(utterance_id, None))
        try:
            return await self._follow(utterance_id, stop, feed)
        except (Exception, asyncio.CancelledError):
            self.stop()
            raise
        finally:
            self._close(utterance_id)
            self._player.end_utterance(utterance_id)

    def stop(self) -> PlaybackCut | None:
        """Stops synthesis and both lanes.

        Returns:
            The cut of the utterance being spoken, or None. The finished clauses of that
            utterance are heard whole, its first other clause contributes the words heard of it,
            and every later clause, queued, synthesising or still to come, is unheard. The words
            heard of an unsealed clause are the words that end within its played seconds at the
            engine's speaking rate, `speech.pocket_chars_per_s` or `speech.qwen_chars_per_s`. The
            answer is None when every clause of the utterance has played all its samples and its
            feed has ended, and before the utterance's first sample plays.
        """
        with self._lock:
            self._stop_event.set()
            self._stop_event = threading.Event()
            player = self._player
            states = {} if player is None else player.stop()
        first = None
        for utterance_id, texts in self._texts.items():
            ids = [_clause_id(utterance_id, index) for index in range(len(texts))]
            played = [states.get(clause_id, UNPLAYED) for clause_id in ids]
            self._finished.update(c for c, state in zip(ids, played, strict=True) if state.finished)
            feed = self._feeds.get(utterance_id)
            labels = [_label(t, w) for t, w in zip(texts, self._written[utterance_id], strict=True)]
            cut = utterance_cut(
                utterance_id,
                labels,
                played,
                (feed is None or feed.done()) and not self._pending.get(utterance_id),
                self._chars_per_s,
                self._speech_ids[utterance_id],
            )
            if cut is not None:
                self._cuts[utterance_id] = cut
                logger.debug(
                    "Playback cut: clause={} at={:.2f}",
                    _clause_id(utterance_id, cut.clause_index),
                    cut.fraction_played,
                )
                first = first or cut
        return first

    def play_cue(self, samples: np.ndarray) -> None:
        """Plays 24 kHz float32 mono samples once, outside the lanes and their events."""
        if self._player is not None:
            self._player.play_cue(samples)

    def is_playing(self) -> bool:
        """Returns whether a clause is playing or waiting in either lane."""
        return self._player is not None and self._player.active()

    def speaking(self) -> bool:
        """Returns whether an utterance is open.

        The utterance is open from `say()` until its result, its error or its cancel.
        """
        return bool(self._texts)

    def audio_started(self) -> bool:
        """Returns whether an open utterance has played its first sample."""
        return bool(self._sounded)

    def unplayed_s(self) -> float:
        """Returns the seconds of audio still to play, from the characters of unplayed clauses.

        A clause counts its characters not yet played, and a clause waiting for synthesis all of
        them, at the engine's speaking rate.
        """
        if self._player is None:
            return 0.0
        states = self._player.states()
        chars = 0.0
        for utterance_id, texts in self._texts.items():
            for index, text in enumerate(texts):
                state = states.get(_clause_id(utterance_id, index), UNPLAYED)
                if not state.finished:
                    chars += len(text) * (1.0 - state.fraction)
            chars += sum(len(clause.text) for clause in self._pending[utterance_id])
        return chars / self._chars_per_s

    def current_clause_text(self) -> str | None:
        """Returns the text of the clause being played, or None between clauses.

        A clause that waits for more audio is the clause being played.
        """
        playing = self._in_progress(include_dry=True)
        return None if playing is None else playing[0]

    def current_clause_progress(self) -> tuple[str, float] | None:
        """Returns the text of the clause being played and the fraction of it played.

        Returns None between clauses and for a clause that waits for more audio.
        """
        return self._in_progress(include_dry=False)

    def _in_progress(self, include_dry: bool) -> tuple[str, float] | None:
        if self._player is None:
            return None
        skipped = set() if include_dry else self._player.starved()
        for clause_id, fraction in self._player.progress().items():
            if 0.0 < fraction < 1.0 and clause_id not in skipped:
                utterance_id, index = self._clauses[clause_id]
                return self._texts[utterance_id][index], fraction
        return None

    def _load(self) -> None:
        self._engine.load()

    def _open(self, utterance_id: str) -> None:
        self._texts[utterance_id] = []
        self._written[utterance_id] = []
        self._speech_ids[utterance_id] = []
        self._jobs[utterance_id] = []
        self._pending[utterance_id] = []
        self._after_break[utterance_id] = False

    def _register(self, utterance_id: str, text: str, written: str, speech_id: str | None) -> str:
        texts = self._texts[utterance_id]
        clause_id = _clause_id(utterance_id, len(texts))
        self._clauses[clause_id] = (utterance_id, len(texts))
        texts.append(text)
        self._written[utterance_id].append(written)
        self._speech_ids[utterance_id].append(speech_id)
        self._player.label(clause_id, _label(text, written))
        return clause_id

    async def _feed(
        self,
        clauses: AsyncIterator[SpokenClause],
        utterance_id: str,
        stop: threading.Event,
    ) -> None:
        async for clause in clauses:
            if not stop.is_set():
                self._submit_clause(clause, utterance_id)

    def _submit_clause(self, clause: SpokenClause, utterance_id: str) -> None:
        if clause.text.strip():
            self._pending[utterance_id].append(clause)

    def _dispatch(self, utterance_id: str, stop: threading.Event) -> None:
        pending = self._pending[utterance_id]
        if not pending or stop.is_set() or any(not job.done() for job in self._jobs[utterance_id]):
            return
        group = [pending.pop(0)]
        if self._texts[utterance_id]:
            while (
                pending
                and pending[0].lane == group[-1].lane
                and pending[0].speech_id == group[-1].speech_id
                and not _paragraph_break(_written(group[-1]))
            ):
                group.append(pending.pop(0))
        text = joined_text([clause.text.strip() for clause in group])
        written = _group_written([_written(clause) for clause in group])
        pause = 0.0
        if self._after_break[utterance_id]:
            pause = max(0.0, self._pause_s() - self._player.idle_since(group[0].lane))
        self._after_break[utterance_id] = _paragraph_break(_written(group[-1]))
        clause_id = self._register(utterance_id, text, written, group[0].speech_id)
        logger.debug("TTS request: utterance={} chars={}", utterance_id, len(text))
        job = self._executor.submit(self._synthesize, group[0].lane, clause_id, text, stop, pause)
        self._jobs[utterance_id].append(job)

    def _pause_s(self) -> float:
        draw = self._rng.normal(self._speech.paragraph_pause_s, self._speech.paragraph_pause_sd_s)
        mean, sd = self._speech.paragraph_pause_s, self._speech.paragraph_pause_sd_s
        return float(np.clip(draw, mean - 2 * sd, mean + 2 * sd))

    def _synthesize(
        self, lane: Lane, clause_id: str, text: str, stop: threading.Event, pause: float
    ) -> None:
        if stop.is_set():
            return
        started = time.perf_counter()
        audio = 0
        if pause:
            self._enqueue_silence(lane, np.zeros(round(pause * SAMPLE_RATE), np.float32), stop)
        for samples in self._chunks(text, stop):
            audio += len(samples)
            self._enqueue(lane, clause_id, samples, False, stop)
        self._enqueue(lane, clause_id, EMPTY, True, stop)
        synth_s = time.perf_counter() - started
        audio_s = audio / SAMPLE_RATE
        logger.debug(
            "Clause synthesised: clause={} chars={} audio_s={:.2f} synth_s={:.2f} rtf={:.2f}",
            clause_id,
            len(text),
            audio_s,
            synth_s,
            synth_s / audio_s if audio else 0.0,
        )

    def _chunks(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]:
        """Returns the output samples of `text`: its kept clip, or the engine's audio."""
        clip = self._clips.get(text)
        return iter(clip) if clip is not None else self._voiced(text, stop)

    def _voiced(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]:
        for samples in self._engine.synthesize(text, stop):
            yield np.clip(samples * self._gain, -1.0, 1.0)

    def _render(self, text: str) -> list[np.ndarray]:
        return list(self._voiced(text, threading.Event()))

    def _enqueue_silence(self, lane: Lane, samples: np.ndarray, stop: threading.Event) -> None:
        with self._lock:
            if not stop.is_set():
                self._player.enqueue_silence(lane, samples)

    def _enqueue(
        self, lane: Lane, clause_id: str, samples: np.ndarray, final: bool, stop: threading.Event
    ) -> None:
        with self._lock:
            if not stop.is_set():
                utterance_id = self._clauses[clause_id][0]
                self._player.enqueue(lane, clause_id, utterance_id, samples, final)

    async def _follow(
        self, utterance_id: str, stop: threading.Event, feed: asyncio.Task[None] | None
    ) -> SpokenResult:
        texts = self._texts[utterance_id]
        states: dict[str, ClauseState] = {}
        first_audio_ts = None
        while not stop.is_set():
            self._dispatch(utterance_id, stop)
            states = self._player.states()
            ids = [_clause_id(utterance_id, index) for index in range(len(texts))]
            if first_audio_ts is None and any(
                states.get(clause_id, UNPLAYED).fraction > 0.0 for clause_id in ids
            ):
                first_audio_ts = time.time()
                self._sounded.add(utterance_id)
            if feed is not None and feed.done():
                feed.result()
            for job in self._jobs[utterance_id]:
                if job.done():
                    job.result()
            fed = feed is None or feed.done()
            if (
                fed
                and not self._pending[utterance_id]
                and all(states.get(clause_id, UNPLAYED).finished for clause_id in ids)
            ):
                break
            await asyncio.sleep(POLL_S)
        ids = [_clause_id(utterance_id, index) for index in range(len(texts))]
        cut = self._cuts.get(utterance_id)
        if not stop.is_set():
            spoken = joined_text(self._written[utterance_id])
        elif cut is not None:
            spoken = cut.spoken_prefix
        else:
            written = self._written[utterance_id]
            spoken = joined_text(
                [w for c, w in zip(ids, written, strict=True) if c in self._finished]
            )
        played = [c for c in ids if not stop.is_set() or c in self._finished]
        return SpokenResult(
            utterance_id=utterance_id,
            text_spoken=spoken,
            first_audio_ts=first_audio_ts,
            finished_ts=time.time(),
            was_stopped=stop.is_set(),
            cut=cut,
            played_ids=self._played_ids(utterance_id, played),
        )

    def _played_ids(self, utterance_id: str, played: list[str]) -> list[str]:
        """Returns the speech ids whose clauses are all among the `played` clause ids."""
        ids = self._speech_ids[utterance_id]
        clauses = [_clause_id(utterance_id, index) for index in range(len(ids))]
        whole = [
            speech_id
            for speech_id in dict.fromkeys(i for i in ids if i is not None)
            if all(c in played for c, i in zip(clauses, ids, strict=True) if i == speech_id)
        ]
        return whole

    def _close(self, utterance_id: str) -> None:
        texts = self._texts.pop(utterance_id)
        del self._written[utterance_id]
        del self._speech_ids[utterance_id]
        del self._jobs[utterance_id]
        del self._pending[utterance_id]
        del self._after_break[utterance_id]
        self._sounded.discard(utterance_id)
        self._cuts.pop(utterance_id, None)
        for index in range(len(texts)):
            clause_id = _clause_id(utterance_id, index)
            del self._clauses[clause_id]
            self._finished.discard(clause_id)


def _clause_id(utterance_id: str, index: int) -> str:
    return f"{utterance_id}-{index}"


def _written(clause: SpokenClause) -> str:
    return clause.written or clause.text.strip()


def _label(text: str, written: str) -> str:
    return text + written[len(written.rstrip()) :]


def _group_written(parts: list[str]) -> str:
    return _label(joined_text(parts), parts[-1])


def _paragraph_break(written: str) -> bool:
    return written[len(written.rstrip()) :].count("\n") >= 2
