import asyncio
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Protocol

from jarvis.contracts.ports.clause_speaker_port import ClauseSpeakerPort
from jarvis.contracts.records.answer_unit import AnswerUnit
from jarvis.contracts.records.heard import Heard
from jarvis.contracts.records.playback_cut import PlaybackCut
from jarvis.contracts.records.turn_record import TurnRecord

if TYPE_CHECKING:
    from jarvis.brain.reply import Reply


class ResponderPort(Protocol):
    """System 1, the conversational self that answers turns and notices."""

    def listen(
        self, heard: Heard, utterance_id: str, audio_end_ts: float
    ) -> "asyncio.Future[Reply]":
        """Takes the piece `heard`, the words said since the previous piece, and returns its reply.

        `heard` covers the audio up to `audio_end_ts` of the utterance `utterance_id`. The future
        resolves with the `Reply` that carries the piece, a draft that replaces the one before
        it. The reply's `ready` is set at its first answer sentence, its first tool call or its
        end; its `outcome` names which. The reply's tool calls wait for the commit.
        """
        ...

    def expect_more(self) -> None:
        """Prepares for the next draft: the owner speaks again during a draft.

        The draft and its reply stay as they are.
        """
        ...

    def drop_draft(self) -> None:
        """Drops the owner's words: the draft and its words leave the session.

        The notices the draft carried keep waiting.
        """
        ...

    async def stop(self, cut: PlaybackCut | None = None) -> None:
        """Stops the running reply at a barge-in and rewinds the session to what happened.

        `cut` is where playback stopped. A committed reply's tool calls are denied from then on;
        it is interrupted and the session continues from the latest step that completed an
        action or whose speech played in full, in a task of the responder that its next query
        waits for. A draft is cut at once.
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

    def inject(self, conversation_id: str) -> AsyncIterator[AnswerUnit]:
        """Streams the reply of the turn Jarvis starts in `conversation_id` for the notices."""
        ...

    async def injection_heard(self) -> None:
        """Ends the turn Jarvis started, which ran to its end or was cut after its first sound.

        Its notices are told when its query reached Claude.
        """
        ...

    def drop_injection(self) -> None:
        """Drops the turn Jarvis started, cut before its first sound: its query leaves the session.

        Its notices keep waiting.
        """
        ...

    @property
    def failing(self) -> bool:
        """Whether a query failed and none has completed since."""
        ...

    def connection_line(self) -> str:
        """Returns the line spoken when Claude cannot be reached."""
        ...

    @property
    def voice(self) -> ClauseSpeakerPort:
        """The voice that speaks the answer sentences."""
        ...
