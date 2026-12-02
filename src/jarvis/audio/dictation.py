import asyncio
import re
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import Any

import numpy as np
from loguru import logger

from jarvis.audio.mic_stream import SAMPLE_RATE
from jarvis.audio.streaming_transcriber import StreamingTranscriber
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.records.word import Word
from jarvis.ids import new_id

SENTENCE_END = re.compile(r"[.?!]$")
STABLE_PARTIALS = 2
"""Partials that must show the same settled sentences before they commit; measured in
research/notes/r13_transcription_v2.md (two partials commit what one does, with a margin)."""
NEAR_TIMED_S = 2.0
"""The distance below the stream's timed span at which a recording commits its audio anyway."""
CUT_SEARCH_S = 2 * NEAR_TIMED_S
"""The newest stretch of audio searched for the quietest point of a forced cut."""
QUIET_WINDOW_S = 0.2


class Dictation:
    """One recording of transcription mode: its audio, its committed sentences and its stream.

    `feed(block, ts)` appends microphone audio and streams it to Parakeet. Each partial reaches
    `partial(words)`: the settled part of a partial is its words up to the last word ending in
    `.`, `?` or `!` that another word follows; when the settled words read the same in
    `STABLE_PARTIALS` partials in a row and the last of them ends within the stream's timed span,
    their text, passed through `correct`, joins the committed text, the audio up to that word's
    end leaves the recording, and the stream starts again there. A comma commits nothing. A
    partial whose first word starts before the current stream is a late one from the stream
    before and is ignored. When the audio since the last commit reaches `NEAR_TIMED_S` below the
    timed span, `feed` cuts at the quietest `QUIET_WINDOW_S` stretch of the newest `CUT_SEARCH_S`
    seconds, queues one batch pass over the audio up to the cut, drops that audio and restarts
    the stream there; a stretch of silence leaves no text and the audio stays bounded.
    `finish()` queues one batch pass over the audio the commits left, releases the stream and
    returns a coroutine for the recording's text: the committed text, the cut passes and the
    last pass, each corrected and joined by single spaces. `committed` holds the sentences
    committed from partials.
    """

    def __init__(
        self,
        transcriber: StreamingTranscriber,
        correct: Callable[[list[Word]], str],
    ):
        self._transcriber = transcriber
        self._correct = correct
        self._id = new_id("D")
        self._pieces: list[str | Future[FinalTranscript]] = []
        self._blocks: list[np.ndarray] = []
        self._samples = 0
        self._start_ts: float | None = None
        self._settled: list[str] | None = None
        self._seen = 0

    @property
    def committed(self) -> str:
        """Returns the text committed so far."""
        return " ".join(piece for piece in self._pieces if isinstance(piece, str))

    def feed(self, block: np.ndarray, ts: float):
        """Appends one microphone block whose first sample is at `ts` and streams it."""
        if self._start_ts is None:
            self._start_ts = ts
            self._transcriber.begin(self._id, ts)
        self._blocks.append(block)
        self._samples += len(block)
        self._transcriber.feed(block)
        if self._samples / SAMPLE_RATE >= self._transcriber.timed_s - NEAR_TIMED_S:
            self._cut_quietest()

    def partial(self, words: list[Word]):
        """Commits the settled sentences of one partial once they hold steady."""
        if self._start_ts is None or not words or words[0].start_ts < self._start_ts - 0.05:
            return
        last = max(
            (i for i, word in enumerate(words[:-1]) if SENTENCE_END.search(word.text)),
            default=None,
        )
        if last is None:
            self._settled, self._seen = None, 0
            return
        settled = [word.text for word in words[: last + 1]]
        self._seen = self._seen + 1 if settled == self._settled else 1
        self._settled = settled
        cut_ts = words[last].end_ts
        if self._seen < STABLE_PARTIALS or cut_ts - self._start_ts > self._transcriber.timed_s:
            return
        self._pieces.append(self._correct(words[: last + 1]))
        self._cut(cut_ts)

    def finish(self) -> Coroutine[Any, Any, str]:
        """Queues the pass over the audio after the last commit and returns the text's coroutine."""
        tail = None
        if self._start_ts is not None and self._samples:
            tail = self._transcriber.final(self._audio(), self._start_ts)
        self._transcriber.abandon()
        return self._collect(tail)

    async def _collect(self, tail: Future[FinalTranscript] | None) -> str:
        parts: list[str] = []
        for piece in [*self._pieces, *([] if tail is None else [tail])]:
            if isinstance(piece, str):
                parts.append(piece)
                continue
            final = await asyncio.wrap_future(piece)
            parts.append(self._correct(final.words))
        text = " ".join(part for part in parts if part.strip())
        logger.debug(
            "Dictation finished: dictation={} parts={} chars={}", self._id, len(parts), len(text)
        )
        return text

    def _audio(self) -> np.ndarray:
        """Returns the audio since the last cut as one array."""
        if len(self._blocks) > 1:
            self._blocks = [np.concatenate(self._blocks)]
        return self._blocks[0] if self._blocks else np.zeros(0, dtype=np.float32)

    def _cut_quietest(self):
        """Commits the audio up to the quietest point of the newest `CUT_SEARCH_S` seconds."""
        assert self._start_ts is not None
        audio = self._audio()
        window = round(QUIET_WINDOW_S * SAMPLE_RATE)
        first = max(0, len(audio) - round(CUT_SEARCH_S * SAMPLE_RATE))
        count = (len(audio) - first) // window
        energy = np.square(audio[first : first + count * window]).reshape(count, -1).mean(axis=1)
        index = first + int(np.argmin(energy)) * window + window // 2
        self._pieces.append(self._transcriber.final(audio[:index], self._start_ts))
        self._cut(self._start_ts + index / SAMPLE_RATE)

    def _cut(self, cut_ts: float):
        assert self._start_ts is not None
        audio = self._audio()
        index = min(len(audio), max(0, round((cut_ts - self._start_ts) * SAMPLE_RATE)))
        remaining = audio[index:]
        self._blocks = [remaining]
        self._samples = len(remaining)
        self._start_ts = cut_ts
        self._settled, self._seen = None, 0
        self._transcriber.begin(self._id, cut_ts)
        self._transcriber.feed(remaining)
