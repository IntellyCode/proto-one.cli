import asyncio
from typing import TYPE_CHECKING, Literal

from jarvis.brain.exchange import Exchange
from jarvis.contracts import AnswerUnit, Line, Notice, ToolAnswered, ToolCalled
from jarvis.ids import new_id
from jarvis.signals.reply_reader import NOTHING

if TYPE_CHECKING:
    from jarvis.brain.responder_session import ResponderSession

Outcome = Literal["words", "tool", "nothing", "ended"]

END = object()
"""The item that closes `Generation.queue`."""


class Generation:
    """One query of System 1: what it carries, what comes of it and whether its turn committed.

    A draft answers an utterance ahead of its commit and has its `utterance_id`; a typed or held
    turn has its `lines` alone, and the turn about the notices has neither. `lines` are the owner's
    words the query answers and `earlier` his committed words the session has yet to hold. `news`
    and `caught_up` (the catch-up lines) are the rest of what the query carries, and `session` is
    where it went, None until it is sent; `mark` is the speech ledger's mark ahead of its `speak`
    calls. `reply_id` names the reply on its tool events, empty while it is a draft. `usage_line`
    is the line said for a query refused while usage is spent, empty when none is said.

    The answer's sentences go into `queue`, closed by `END`, and into `units`. `outcome` names what
    the query does, None until it shows: `words`, `nothing` (`<|nothing|>`), `tool`, or `ended`.
    `decide()` sets whether the turn commits and `cleared()` waits for that verdict: a tool call
    runs on True, and `cut` denies every later one.

    Args:
        exchange: The lines the memory pass reads of this query.
        conversation_id: The conversation it answers, or None while none is named.
        lines: The owner's words it answers, oldest first.
        utterance_id: The utterance of a draft, None for a committed turn.
    """

    def __init__(
        self,
        exchange: Exchange,
        conversation_id: str | None,
        lines: list[Line],
        utterance_id: str | None = None,
    ):
        self.gen = new_id("G")
        self.reply_id = ""
        self.exchange = exchange
        self.conversation_id = conversation_id
        self.lines = lines
        self.utterance_id = utterance_id
        self.earlier: list[Line] = []
        self.news: list[Notice] = []
        self.caught_up: list[str] = []
        self.session: ResponderSession | None = None
        self.mark = 0
        self.task: asyncio.Task[None] | None = None
        self.queue: asyncio.Queue[object] = asyncio.Queue()
        self.units: list[str] = []
        self.tool_events: list[ToolCalled | ToolAnswered] = []
        self.outcome: Outcome | None = None
        self.opened = False
        self.acted = False
        self.failed = False
        self.usage_line = ""
        self.cut = False
        self.committed = False
        self.decided = asyncio.Event()
        if utterance_id is None:
            self.decide(True)

    @property
    def unprompted(self) -> bool:
        """Returns whether Jarvis starts this turn himself, about the notices."""
        return self.utterance_id is None and not self.lines

    def decide(self, committed: bool):
        """Sets whether the turn commits; a refusal drops the held tool events."""
        self.committed = committed
        self.decided.set()
        if not committed:
            self.tool_events.clear()

    async def cleared(self) -> bool:
        """Waits for the verdict and returns whether the turn committed."""
        await self.decided.wait()
        return self.committed

    @property
    def speech_waiting(self) -> bool:
        """Returns whether a speech unit waits in `queue`."""
        return any(
            isinstance(item, AnswerUnit) and NOTHING not in item.text
            for item in list(self.queue._queue)  # type: ignore[attr-defined]
        )

    def mark_ready(self, outcome: Outcome):
        """Sets `outcome` while it is None."""
        self.outcome = self.outcome or outcome

    def supersede(self):
        """Removes every answer unit waiting in `queue` and keeps its other items in order."""
        waiting = [self.queue.get_nowait() for _ in range(self.queue.qsize())]
        for item in waiting:
            if not isinstance(item, AnswerUnit):
                self.queue.put_nowait(item)

    def finish(self):
        """Closes `queue` once the query's task is over."""
        self.queue.put_nowait(END)
        self.mark_ready("ended")
