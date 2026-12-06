import asyncio
import time
from collections.abc import AsyncIterator, Callable

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import (
    ClauseStarted,
    PlaybackChanged,
    PlaybackCut,
    SpokenClause,
    SpokenResult,
)
from jarvis.speech.joined_text import joined_text


class TextSpeechOutput:
    """The speech output port for text: a reply shows clause by clause and is written once.

    `say()` publishes a `ClauseStarted` for each clause as it arrives, so the live area shows
    it, and when the reply ends or is stopped writes the reply's clauses through `write` as one
    entry. `stop()` ends the reply after the clause last shown; a shown clause counts as fully
    played. A reply publishes `PlaybackChanged` with `typed` set, playing at its first clause
    and idle when `say()` ends, after the entry is written. Each clause carries the speech id of
    its `speak` call; a stop cuts the call of the last written clause, and the result lists the
    calls written whole. `unplayed_s()` is 0.0: a clause appears whole, and `keep()` keeps no clip.
    """

    def __init__(self, write: Callable[[str], None], config: TtsConfig, bus: EventBus):
        self._write = write
        self._bus = bus
        self._stop_event = asyncio.Event()
        self._written: dict[str, list[str]] = {}
        self._speech: dict[str, list[str | None]] = {}
        self._last: str | None = None
        self._cuts: dict[str, PlaybackCut] = {}
        self._feeds: set[asyncio.Task[None]] = set()

    async def say(
        self, clauses: AsyncIterator[SpokenClause], utterance_id: str
    ) -> SpokenResult:
        """Shows each clause as it arrives and writes the reply as one entry when it ends.

        Returns once the stream ends or `stop()` has cut the reply. After a stop the remaining
        clauses are consumed and discarded in the background. A cancel of this call closes the
        reply and propagates.

        Args:
            clauses: The clauses of one turn, in spoken order.
            utterance_id: Identifies the reply in the result and in a cut.

        Returns:
            The written text and the cut when stopped.
        """
        stop = self._stop_event
        written = self._written[utterance_id] = []
        speech = self._speech[utterance_id] = []
        feed = asyncio.create_task(self._feed(clauses, utterance_id, written, stop))
        self._feeds.add(feed)
        feed.add_done_callback(self._feeds.discard)
        stopped = asyncio.create_task(stop.wait())
        try:
            await asyncio.wait({feed, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if written:
                self._write(joined_text(written))
                self._publish(False, utterance_id)
        finally:
            stopped.cancel()
            del self._written[utterance_id]
            del self._speech[utterance_id]
        if not stop.is_set():
            feed.result()
        cut = self._cuts.pop(utterance_id, None)
        ids = [i for i in speech if cut is None or i != cut.speech_id] if stop.is_set() else speech
        played = list(dict.fromkeys(i for i in ids if i is not None))
        return _result(utterance_id, joined_text(written), stop.is_set(), cut, played)

    async def keep(self, text: str) -> None:
        """Keeps nothing: a clause appears as written."""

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
        ids = self._speech[self._last]
        own = [w for w, i in zip(written, ids, strict=True) if i == ids[-1]]
        cut = PlaybackCut(
            utterance_id=self._last,
            clause_index=len(written) - 1,
            clause_text=written[-1].strip(),
            fraction_played=1.0,
            spoken_prefix=joined_text(written),
            speech_id=ids[-1],
            speech_prefix="" if ids[-1] is None else joined_text(own),
        )
        self._cuts[self._last] = cut
        return cut

    def is_playing(self) -> bool:
        """Returns whether a reply is being written."""
        return bool(self._written)

    def speaking(self) -> bool:
        """Returns whether a reply is being written."""
        return bool(self._written)

    def audio_started(self) -> bool:
        """Returns whether a reply is being written."""
        return bool(self._written)

    def unplayed_s(self) -> float:
        """Returns 0.0: a written clause appears whole."""
        return 0.0

    def current_clause_text(self) -> str | None:
        """Returns the last written clause of the reply in progress, or None between replies."""
        written = self._written.get(self._last) if self._last is not None else None
        return written[-1].strip() if written else None

    def current_clause_progress(self) -> tuple[str, float] | None:
        """Returns None: a written clause appears whole."""
        return None

    async def _feed(
        self,
        clauses: AsyncIterator[SpokenClause],
        utterance_id: str,
        written: list[str],
        stop: asyncio.Event,
    ) -> None:
        async for clause in clauses:
            if not stop.is_set() and (text := clause.text.strip()):
                self._emit(utterance_id, written, text, clause.written or text, clause.speech_id)

    def _emit(
        self, utterance_id: str, written: list[str], text: str, raw: str, speech_id: str | None
    ) -> None:
        if not written:
            self._publish(True, utterance_id)
        self._bus.publish(
            ClauseStarted(
                ts=time.time(),
                utterance_id=utterance_id,
                clause_id=f"{utterance_id}-{len(written)}",
                text=text,
                seconds=None,
            )
        )
        written.append(raw)
        self._speech[utterance_id].append(speech_id)
        self._last = utterance_id

    def _publish(self, playing: bool, utterance_id: str):
        logger.debug(
            "Typed reply state changed: state={} utt={}",
            "playing" if playing else "idle",
            utterance_id,
        )
        self._bus.publish(
            PlaybackChanged(
                ts=time.time(), playing=playing, utterance_id=utterance_id, typed=True
            )
        )


def _result(
    utterance_id: str, text: str, was_stopped: bool, cut: PlaybackCut | None, played: list[str]
) -> SpokenResult:
    return SpokenResult(
        utterance_id=utterance_id,
        text_spoken=text,
        first_audio_ts=None,
        finished_ts=time.time(),
        was_stopped=was_stopped,
        cut=cut,
        played_ids=played,
    )
