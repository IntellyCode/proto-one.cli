import asyncio
import time
from collections.abc import AsyncIterator, Callable

from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import Lane, PlaybackCut, SpokenResult
from jarvis.speech.clause_splitter import ClauseSplitter


class TextSpeechOutput:
    """The speech output port for text mode: each reply is written clause by clause.

    Clauses close at the same boundaries as in `SpeechOutput`, set by `tts.clause_min_words`
    and `tts.clause_deadline_ms`, and each one is written as soon as it closes. `stop()` ends
    writing after the clause last written; a written clause counts as fully played.
    """

    def __init__(self, write: Callable[[str], None], config: TtsConfig):
        self._write = write
        self._config = config
        self._stop_event = asyncio.Event()
        self._written: dict[str, list[str]] = {}
        self._last: str | None = None
        self._cuts: dict[str, PlaybackCut] = {}
        self._feeds: set[asyncio.Task[None]] = set()

    async def say(self, chunks: AsyncIterator[str], lane: Lane, utterance_id: str) -> SpokenResult:
        """Writes the streamed text clause by clause.

        Returns once the stream ends or `stop()` has cut the reply. After a stop the remaining
        chunks are consumed and discarded in the background.

        Args:
            chunks: Text deltas of the reply.
            lane: The lane of the reply.
            utterance_id: Identifies the reply in the result and in a cut.

        Returns:
            The written text and the cut when stopped.
        """
        stop = self._stop_event
        written = self._written[utterance_id] = []
        feed = asyncio.create_task(self._feed(chunks, utterance_id, written, stop))
        self._feeds.add(feed)
        feed.add_done_callback(self._feeds.discard)
        stopped = asyncio.create_task(stop.wait())
        await asyncio.wait({feed, stopped}, return_when=asyncio.FIRST_COMPLETED)
        stopped.cancel()
        del self._written[utterance_id]
        if not stop.is_set():
            feed.result()
        cut = self._cuts.pop(utterance_id, None)
        return _result(utterance_id, " ".join(written), stop.is_set(), cut)

    async def play_clip(self, name: str, utterance_id: str) -> SpokenResult:
        """Writes the clip's phrase and returns it as spoken."""
        self._write(name)
        return _result(utterance_id, name, False, None)

    def stop(self) -> PlaybackCut | None:
        """Ends every reply in progress after its last written clause.

        Returns:
            The last written clause of the reply written most recently, with fraction played
            1.0 and every written clause of that reply as the spoken prefix, or None when no
            reply in progress has written a clause.
        """
        self._stop_event.set()
        self._stop_event = asyncio.Event()
        written = self._written.get(self._last) if self._last is not None else None
        if not written:
            return None
        cut = PlaybackCut(
            utterance_id=self._last,
            clause_text=written[-1],
            fraction_played=1.0,
            spoken_prefix=" ".join(written),
        )
        self._cuts[self._last] = cut
        return cut

    def is_playing(self) -> bool:
        """Returns whether a reply is being written."""
        return bool(self._written)

    def current_clause_text(self) -> str | None:
        """Returns the last written clause of the reply in progress, or None between replies."""
        written = self._written.get(self._last) if self._last is not None else None
        return written[-1] if written else None

    async def _feed(
        self,
        chunks: AsyncIterator[str],
        utterance_id: str,
        written: list[str],
        stop: asyncio.Event,
    ) -> None:
        splitter = ClauseSplitter(
            self._config.clause_min_words, self._config.clause_deadline_ms / 1000
        )
        async for delta in chunks:
            if not stop.is_set():
                self._emit(utterance_id, written, splitter.feed(delta, time.monotonic()))
        if not stop.is_set():
            self._emit(utterance_id, written, splitter.flush())

    def _emit(self, utterance_id: str, written: list[str], clauses: list[str]) -> None:
        for clause in clauses:
            self._write(clause)
            written.append(clause)
            self._last = utterance_id


def _result(
    utterance_id: str, text: str, was_stopped: bool, cut: PlaybackCut | None
) -> SpokenResult:
    return SpokenResult(
        utterance_id=utterance_id,
        text_spoken=text,
        first_audio_ts=None,
        finished_ts=time.time(),
        was_stopped=was_stopped,
        cut=cut,
    )
