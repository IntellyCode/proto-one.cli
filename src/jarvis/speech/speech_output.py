import asyncio
import threading
import time
from collections.abc import AsyncIterator
from concurrent.futures import Future, ThreadPoolExecutor

import numpy as np
from loguru import logger

from jarvis.config.bridge_config import BridgeConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import Lane, PlaybackCut, SpokenResult
from jarvis.speech.audio_player import AudioPlayer
from jarvis.speech.clause_splitter import ClauseSplitter
from jarvis.speech.clip_bank import PHRASES, ClipBank
from jarvis.speech.pocket_tts_engine import PocketTtsEngine

ENGINES: dict[str, type[PocketTtsEngine]] = {"pocket": PocketTtsEngine}
POLL_S = 0.005
EMPTY = np.zeros(0, np.float32)


class SpeechOutput:
    """Streamed text to speech on the bridge and answer lanes; implements `SpeechOutputPort`.

    `say()` splits the streamed text into clauses and hands each closed clause to the tts
    thread, which synthesises it with the engine named by `tts.engine` in the voice `tts.voice`
    and feeds its chunks into the clause's lane of the player. Every clause in flight shares one
    stop event; `stop()` sets it, empties both lanes and starts a fresh event for later
    utterances. With `bridge.clip_bank` on, `start()` renders the clip bank on the tts thread
    after the engine loads.
    """

    def __init__(self, config: TtsConfig, bridge_config: BridgeConfig):
        self._config = config
        self._bridge_config = bridge_config
        self._engine = ENGINES[config.engine](config.voice, config.frames_after_eos)
        self._clips = ClipBank()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._texts: dict[str, list[str]] = {}
        self._clauses: dict[str, tuple[str, int]] = {}
        self._jobs: dict[str, list[Future[None]]] = {}
        self._cuts: dict[str, PlaybackCut] = {}
        self._feeds: set[asyncio.Task[None]] = set()
        self._player: AudioPlayer | None = None
        self._ready = asyncio.Event()

    async def start(self) -> None:
        """Loads the engine and the clip bank on the tts thread, then opens the output stream."""
        await asyncio.get_running_loop().run_in_executor(self._executor, self._load)
        self._player = AudioPlayer(self._config.output_device, self._config.blocksize)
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

    async def say(self, chunks: AsyncIterator[str], lane: Lane, utterance_id: str) -> SpokenResult:
        """Speaks the streamed text on `lane`.

        Returns once the last clause has played or `stop()` has cut the utterance. After a stop
        the remaining chunks are consumed and discarded in the background.

        Args:
            chunks: Text deltas of the reply.
            lane: The player lane for the utterance.
            utterance_id: Identifies the utterance in the result and in a playback cut.

        Returns:
            The spoken text, the time of the first audio block and the cut when stopped.
        """
        await self._ready.wait()
        stop = self._stop_event
        self._open(utterance_id)
        feed = asyncio.create_task(self._feed(chunks, lane, utterance_id, stop))
        self._feeds.add(feed)
        feed.add_done_callback(self._feeds.discard)
        return await self._follow(utterance_id, stop, feed)

    async def play_clip(self, name: str, utterance_id: str) -> SpokenResult:
        """Plays the named clip-bank clip on the bridge lane and returns what was spoken."""
        await self._ready.wait()
        stop = self._stop_event
        samples = self._clips.samples(name)
        self._open(utterance_id)
        clause_id = self._register(utterance_id, name)
        self._enqueue("bridge", clause_id, samples, True, stop)
        return await self._follow(utterance_id, stop, None)

    def stop(self) -> PlaybackCut | None:
        """Stops synthesis and both lanes.

        Returns:
            The cut clause, its fraction played and the words heard of its utterance, or None
            when both lanes were idle.
        """
        with self._lock:
            self._stop_event.set()
            self._stop_event = threading.Event()
            cut = self._player.stop()
        if cut is None:
            return None
        clause_id, fraction = cut
        utterance_id, index = self._clauses[clause_id]
        texts = self._texts[utterance_id]
        words = texts[index].split()
        heard = words[: round(fraction * len(words))]
        playback_cut = PlaybackCut(
            utterance_id=utterance_id,
            clause_text=texts[index],
            fraction_played=fraction,
            spoken_prefix=" ".join([*texts[:index], *heard]),
        )
        self._cuts[utterance_id] = playback_cut
        logger.info("Playback cut in clause {} at {:.0%}", clause_id, fraction)
        return playback_cut

    def is_playing(self) -> bool:
        """Returns whether a clause is playing or waiting in either lane."""
        return self._player is not None and self._player.active()

    def current_clause_text(self) -> str | None:
        """Returns the text of the clause being played, or None between clauses."""
        if self._player is None:
            return None
        for clause_id, fraction in self._player.progress().items():
            if 0.0 < fraction < 1.0:
                utterance_id, index = self._clauses[clause_id]
                return self._texts[utterance_id][index]
        return None

    def _load(self) -> None:
        self._engine.load()
        if self._bridge_config.clip_bank:
            self._clips.render(self._engine, PHRASES)

    def _open(self, utterance_id: str) -> None:
        self._texts[utterance_id] = []
        self._jobs[utterance_id] = []

    def _register(self, utterance_id: str, text: str) -> str:
        texts = self._texts[utterance_id]
        clause_id = _clause_id(utterance_id, len(texts))
        self._clauses[clause_id] = (utterance_id, len(texts))
        texts.append(text)
        return clause_id

    async def _feed(
        self, chunks: AsyncIterator[str], lane: Lane, utterance_id: str, stop: threading.Event
    ) -> None:
        splitter = ClauseSplitter(
            self._config.clause_min_words, self._config.clause_deadline_ms / 1000
        )
        async for delta in chunks:
            if not stop.is_set():
                self._submit(lane, utterance_id, splitter.feed(delta, time.monotonic()), stop)
        if not stop.is_set():
            self._submit(lane, utterance_id, splitter.flush(), stop)

    def _submit(
        self, lane: Lane, utterance_id: str, clauses: list[str], stop: threading.Event
    ) -> None:
        for text in clauses:
            clause_id = self._register(utterance_id, text)
            job = self._executor.submit(self._synthesize, lane, clause_id, text, stop)
            self._jobs[utterance_id].append(job)

    def _synthesize(self, lane: Lane, clause_id: str, text: str, stop: threading.Event) -> None:
        if stop.is_set():
            return
        for samples in self._engine.synthesize(text, stop):
            self._enqueue(lane, clause_id, samples, False, stop)
        self._enqueue(lane, clause_id, EMPTY, True, stop)

    def _enqueue(
        self, lane: Lane, clause_id: str, samples: np.ndarray, final: bool, stop: threading.Event
    ) -> None:
        with self._lock:
            if not stop.is_set():
                self._player.enqueue(lane, clause_id, samples, final)

    async def _follow(
        self, utterance_id: str, stop: threading.Event, feed: asyncio.Task[None] | None
    ) -> SpokenResult:
        texts = self._texts[utterance_id]
        progress: dict[str, float] = {}
        first_audio_ts = None
        while not stop.is_set():
            progress = self._player.progress()
            if first_audio_ts is None and progress.get(_clause_id(utterance_id, 0), 0.0) > 0.0:
                first_audio_ts = time.time()
            if feed is not None and feed.done():
                feed.result()
            for job in self._jobs[utterance_id]:
                if job.done():
                    job.result()
            fed = feed is None or feed.done()
            last = _clause_id(utterance_id, len(texts) - 1)
            if fed and (not texts or progress.get(last) == 1.0):
                break
            await asyncio.sleep(POLL_S)
        ids = [_clause_id(utterance_id, index) for index in range(len(texts))]
        for clause_id in ids:
            del self._clauses[clause_id]
        del self._texts[utterance_id], self._jobs[utterance_id]
        cut = self._cuts.pop(utterance_id, None)
        if not stop.is_set():
            spoken = " ".join(texts)
        elif cut is not None:
            spoken = cut.spoken_prefix
        else:
            spoken = " ".join(t for c, t in zip(ids, texts, strict=True) if progress.get(c) == 1.0)
        return SpokenResult(
            utterance_id=utterance_id,
            text_spoken=spoken,
            first_audio_ts=first_audio_ts,
            finished_ts=time.time(),
            was_stopped=stop.is_set(),
            cut=cut,
        )


def _clause_id(utterance_id: str, index: int) -> str:
    return f"{utterance_id}-{index}"
