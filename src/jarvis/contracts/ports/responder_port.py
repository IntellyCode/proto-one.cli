import asyncio
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Protocol

from jarvis.contracts.literals import HumourType, InjectionKind
from jarvis.contracts.ports.clause_speaker_port import ClauseSpeakerPort
from jarvis.contracts.records.answer_unit import AnswerUnit
from jarvis.contracts.records.heard import Heard
from jarvis.contracts.records.injection import Injection
from jarvis.contracts.records.playback_cut import PlaybackCut
from jarvis.contracts.records.turn_record import TurnRecord

if TYPE_CHECKING:
    from jarvis.brain.reply import Reply


class ResponderPort(Protocol):
    """System 1, the conversational self that answers turns and injections."""

    def listen(
        self, heard: Heard, utterance_id: str, audio_end_ts: float
    ) -> "asyncio.Future[Reply]":
        """Takes the piece `heard`, the words said since the previous piece, and returns its reply.

        `heard` covers the audio up to `audio_end_ts` of the utterance `utterance_id`. The future
        resolves with the `Reply` that carries the piece, or with the running reply while the
        piece queues. The reply's `ready` is set at its first answer sentence, its first tool
        call or its end for the latest piece; its `outcome` names which. The reply's tool calls
        wait for the commit.
        """
        ...

    @property
    def tool_running(self) -> bool:
        """Returns whether a tool call of the running query is in flight."""
        ...

    async def yield_floor(self, played: str = "", cut: PlaybackCut | None = None) -> None:
        """Returns a released reply to listening; interrupts any other running reply.

        `played` holds the words the room heard of the reply and `cut` where playback stopped.
        """
        ...

    def lines_played(self, speech_ids: list[str]) -> None:
        """Records that the lines `speech_ids` played in full."""
        ...

    def mind(
        self, turn: TurnRecord, speech_end_ts: float | None = None
    ) -> AsyncIterator[AnswerUnit]:
        """Streams the reply to `turn` as answer sentences.

        `speech_end_ts` is the time the owner's speech ended, or None for a typed turn. A voice
        turn whose utterance the listening reply carries releases that reply.
        """
        ...

    def inject(self, injection: Injection, conversation_id: str) -> AsyncIterator[AnswerUnit]:
        """Streams the reply to `injection` in `conversation_id`, which carries no speech."""
        ...

    async def interrupt(self, played: str | None = None, cut: PlaybackCut | None = None) -> None:
        """Interrupts the running reply and drains its stream.

        `played`, when given, holds the words the room heard of a released reply and `cut` where
        playback stopped.
        """
        ...

    def streamed(self, injection: Injection) -> bool:
        """Returns whether the query of `inject(injection)` reached System 1's session."""
        ...

    def held(self, source_ref: str, kind: InjectionKind) -> Injection:
        """Opens the next query with a line that the reply to `source_ref` stayed unheard.

        Returns the injection that carries that line alone.
        """
        ...

    @property
    def generating(self) -> bool:
        """Whether System 1 is writing a reply."""
        ...

    def connection_line(self) -> str:
        """Returns the line spoken when Claude cannot be reached."""
        ...

    @property
    def voice(self) -> ClauseSpeakerPort:
        """The voice that speaks the answer sentences."""
        ...

    @property
    def last_humour_types(self) -> list[HumourType]:
        """The humour types tagged in the latest reply."""
        ...
