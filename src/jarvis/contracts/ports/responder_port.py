from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Protocol

from jarvis.contracts.literals import HumourType, InjectionKind
from jarvis.contracts.ports.clause_speaker_port import ClauseSpeakerPort
from jarvis.contracts.records.answer_unit import AnswerUnit
from jarvis.contracts.records.heard import Heard
from jarvis.contracts.records.injection import Injection
from jarvis.contracts.records.turn_record import TurnRecord

if TYPE_CHECKING:
    from jarvis.brain.reply import Reply


class ResponderPort(Protocol):
    """System 1, the conversational self that answers turns and injections."""

    def anticipate(self, heard: Heard, audio_end_ts: float) -> "Reply":
        """Starts the reply to the words `heard` so far, replacing an earlier one, and returns it.

        `heard` covers the audio up to `audio_end_ts`. The reply's `ready` is set at its first
        answer sentence, its first held tool call or its end; its `outcome` names which.
        """
        ...

    def withdraw(self) -> None:
        """Drops the reply started by `anticipate`."""
        ...

    def mind(
        self, turn: TurnRecord, speech_end_ts: float | None = None
    ) -> AsyncIterator[AnswerUnit]:
        """Streams the reply to `turn` as answer sentences.

        `speech_end_ts` is the time the owner's speech ended, or None for a typed turn.
        """
        ...

    def inject(self, injection: Injection, conversation_id: str) -> AsyncIterator[AnswerUnit]:
        """Streams the reply to `injection` in `conversation_id`, which carries no speech."""
        ...

    async def steer(self, injection: Injection) -> bool:
        """Interrupts the running reply and sends `injection` as its next query.

        Returns whether a running reply took it; the reply streams on the running iterator.
        """
        ...

    def heard(self, text: str) -> None:
        """Sets the `[Said aloud]` text of the query the latest steer cut to `text`.

        `text` holds the words the room heard.
        """
        ...

    def heard_last(self, text: str) -> None:
        """Sets the `[Said aloud]` text of the latest finished query to the words that played.

        Removes the line when `text` has no words.
        """
        ...

    async def interrupt(self) -> None:
        """Interrupts the running reply and drains its stream."""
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
    def last_injected_ids(self) -> list[str]:
        """The memory, trait and thought ids injected into the latest query."""
        ...

    @property
    def last_humour_types(self) -> list[HumourType]:
        """The humour types tagged in the latest reply."""
        ...
