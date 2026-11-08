from collections.abc import AsyncIterator
from typing import Protocol

from jarvis.contracts.literals import HumourType
from jarvis.contracts.ports.voice_port import MindEvent, VoicePort
from jarvis.contracts.records.speech_proposal import SpeechProposal
from jarvis.contracts.records.turn_record import TurnRecord


class ResponderPort(Protocol):
    """The conversational voice that answers turns and phrases proposals."""

    def prepare(self, conversation_id: str, text: str) -> None:
        """Starts assembling the context of the voice turn being committed, from `text`."""
        ...

    def mind(self, turn: TurnRecord) -> AsyncIterator[MindEvent]:
        """Streams the reply to `turn` as answer sentences and thinking paragraphs."""
        ...

    def deliver(self, proposal: SpeechProposal) -> AsyncIterator[str]:
        """Streams the phrasing of an instruction proposal."""
        ...

    async def interrupt(self) -> None:
        """Interrupts the running reply and drains its stream."""
        ...

    @property
    def voice(self) -> VoicePort:
        """The voice that words the mind's output."""
        ...

    @property
    def last_humour_types(self) -> list[HumourType]:
        """The humour types tagged in the latest reply."""
        ...
