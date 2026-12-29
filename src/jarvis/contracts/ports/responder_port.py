from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Protocol

from jarvis.contracts.records.answer_unit import AnswerUnit
from jarvis.contracts.records.line import Line
from jarvis.contracts.records.playback_cut import PlaybackCut
from jarvis.contracts.records.turn_record import TurnRecord

if TYPE_CHECKING:
    from jarvis.brain.generation import Generation


class ResponderPort(Protocol):
    """System 1, the conversational self that answers turns and notices.

    A reply is started by `answer` and ends with `ended` or `stop`.
    """

    def listen(self, line: Line, utterance_id: str, audio_end_ts: float) -> "Generation":
        """Returns the draft reply to `line`, the utterance `utterance_id` so far.

        `line` covers the audio up to `audio_end_ts`. The draft replaces the one before it. Its
        `outcome` is set at its first answer sentence, its first tool call or its end, and names
        which. Its tool calls wait for the commit.
        """
        ...

    def hold(self, held: bool) -> None:
        """While `held`, a tool call of the running reply waits, and it runs once the hold ends.

        A sound of the owner's holds the reply's tool calls with its sound. Returns at once.
        """
        ...

    def expect_more(self) -> None:
        """Prepares for the next draft: the owner speaks again during a draft.

        Returns at once; the draft stays as it is.
        """
        ...

    def drop_draft(self) -> None:
        """Drops the owner's words: the draft and its words leave the session.

        Returns at once. The notices the draft carried keep waiting.
        """
        ...

    def answer(
        self,
        conversation_id: str,
        reply_id: str,
        turn: TurnRecord | None = None,
        lines: list[Line] | None = None,
        draft: "Generation | None" = None,
    ) -> AsyncIterator[AnswerUnit]:
        """Starts a reply in `conversation_id` and streams it as answer sentences.

        `reply_id` names the reply on its tool events. `turn` is the turn it answers and `lines`
        the owner's words of that turn, oldest first; `draft` is the draft of its utterance,
        released while it is the open one. With no `turn` the reply is the one Jarvis starts about
        the waiting notices. The query runs on when the listener goes away.
        """
        ...

    async def ended(self, reply_id: str, played_ids: list[str]) -> None:
        """Ends the reply `reply_id`, whose speech ran to its end.

        `played_ids` are the lines that played.
        """
        ...

    async def stop(self, reply_id: str = "", cut: PlaybackCut | None = None) -> None:
        """Stops the open draft and the reply `reply_id` at a barge-in and returns at once.

        `cut` is where playback stopped, None when nothing played. A reply's tool calls are denied
        from then on and an executing one finishes. A reply with a sound or a finished action is
        rewound to the latest step that happened; any other leaves the session, and what it
        carried goes with the next query. The rewind runs in a task of the responder that its
        next query waits for.
        """
        ...

    @property
    def failing(self) -> bool:
        """Whether a query failed and none has completed since."""
        ...

    def failure_line(self, error: Exception) -> str:
        """Returns the line said for the failed query `error`, usage or connection.

        The line counts as said.
        """
        ...
