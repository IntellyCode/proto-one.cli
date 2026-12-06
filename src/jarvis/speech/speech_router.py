from collections.abc import AsyncIterator

from jarvis.contracts import (
    PlaybackCut,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
    TypedMode,
)


class SpeechRouter:
    """Sends each reply to speech or to text; implements `SpeechOutputPort`.

    `say()` hands the clauses to `text` while `mode.on` and to `speech` otherwise. `stop()` stops
    both outputs. `is_playing()` reports audio at the device, so the microphone stays open while
    a reply is written; `speaking()` reports an open utterance of the speech output, the answer
    every decision whether Jarvis is speaking reads; `current_clause_text()` reads whichever output
    has a clause in progress.
    """

    def __init__(self, speech: SpeechOutputPort, text: SpeechOutputPort, mode: TypedMode):
        self._speech = speech
        self._text = text
        self._mode = mode

    async def say(
        self, clauses: AsyncIterator[SpokenClause], utterance_id: str
    ) -> SpokenResult:
        """Speaks or writes the clauses of one reply, by the current mode."""
        output = self._text if self._mode.on else self._speech
        return await output.say(clauses, utterance_id)

    async def keep(self, text: str) -> None:
        """Keeps the clip of `text` in the speech output."""
        await self._speech.keep(text)

    def stop(self) -> PlaybackCut | None:
        """Stops both outputs and returns the cut of the one that was playing, or None."""
        cuts = [self._speech.stop(), self._text.stop()]
        return next((cut for cut in cuts if cut is not None), None)

    def is_playing(self) -> bool:
        """Returns whether audio is playing."""
        return self._speech.is_playing()

    def speaking(self) -> bool:
        """Returns whether an utterance of the speech output is open."""
        return self._speech.speaking()

    def audio_started(self) -> bool:
        """Returns whether an open utterance of the speech output has played its first sample."""
        return self._speech.audio_started()

    def unplayed_s(self) -> float:
        """Returns the seconds of audio the speech output still has to play."""
        return self._speech.unplayed_s()

    def current_clause_text(self) -> str | None:
        """Returns the clause in progress of either output, or None between clauses."""
        return self._speech.current_clause_text() or self._text.current_clause_text()

    def current_clause_progress(self) -> tuple[str, float] | None:
        """Returns the clause in progress of either output and its fraction.

        Returns None between clauses.
        """
        return self._speech.current_clause_progress() or self._text.current_clause_progress()
