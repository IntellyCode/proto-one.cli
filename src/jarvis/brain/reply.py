import asyncio
import time
from typing import Literal

from jarvis.brain.exchange import Exchange
from jarvis.contracts import AnswerUnit, Line, Notice, ToolAnswered, ToolCalled
from jarvis.ids import new_id
from jarvis.signals.reply_reader import NOTHING
from jarvis.turns.answer_queue import drop_answer_units

ReplyState = Literal["listening", "live"]
ReplyOutcome = Literal["words", "tool", "nothing", "ended"]


class Reply:
    """One generation of System 1: the reply to a turn, to the notices or to a draft.

    A `listening` reply is a draft: its units wait in `queue` until `mind()` makes it `live`.
    `lines` are the owner's speech lines a draft answers, the utterance last. `ready` is set once
    the draft knows what it does, and `outcome` names it: `words`, `nothing` (`<|nothing|>`),
    `tool`, or `ended` on an error or a cut. `decide()` settles once whether the reply's turn
    commits, and `cleared()` waits for that verdict: a tool call runs on True.
    """

    def __init__(
        self,
        exchange: Exchange,
        conversation_id: str | None,
        state: ReplyState,
        utterance_id: str | None = None,
        audio_end_ts: float = 0.0,
    ):
        self.gen = new_id("G")
        self.exchange = exchange
        self.conversation_id = conversation_id
        self.state: ReplyState = state
        self.utterance_id = utterance_id
        self.audio_end_ts = audio_end_ts
        self.started_ts = time.monotonic()
        self.queue: asyncio.Queue[object] = asyncio.Queue()
        self.news: list[Notice] = []
        self.news_at = 0
        self.told = False
        self.failed = False
        self.acted = False
        self.released: list[str] = []
        self.streaming = False
        self.reached = False
        self.task: asyncio.Task[None] | None = None
        self.generating = False
        self.cut = False
        self.abandoned = False
        self.finished = False
        self.settled = False
        self.closed = False
        self.listened = state == "listening"
        self.speech_from = 0
        self.speech_to: int | None = None
        self.said_ids: list[str] = []
        self.tool_events: list[ToolCalled | ToolAnswered] = []
        self.lines: list[Line] = []
        self.speech: list[str] = []
        self.opened = False
        self.ready = asyncio.Event()
        self.outcome: ReplyOutcome | None = None
        self.decided = asyncio.Event()
        self.committed = False
        if state == "live":
            self.decide(True)

    def decide(self, committed: bool):
        """Settles whether the reply's turn commits; the first verdict stands."""
        if not self.decided.is_set():
            self.committed = committed
            self.decided.set()
            if not committed:
                self.tool_events.clear()

    async def cleared(self) -> bool:
        """Waits for the verdict and returns whether the reply's turn committed."""
        await self.decided.wait()
        return self.committed

    @property
    def deferred(self) -> bool:
        """Returns whether the reply's said lines stay out of the conversation's lines."""
        return self.state != "live"

    @property
    def speech_waiting(self) -> bool:
        """Returns whether a speech unit waits in `queue`."""
        return any(
            isinstance(item, AnswerUnit) and NOTHING not in item.text
            for item in list(self.queue._queue)  # type: ignore[attr-defined]
        )

    def mark_ready(self, outcome: ReplyOutcome):
        """Sets `ready` with `outcome` while `ready` is clear."""
        if not self.ready.is_set():
            self.outcome = outcome
            self.ready.set()

    def supersede(self) -> bool:
        """Removes every answer unit waiting in `queue`; returns whether any carried speech."""
        spoke = self.speech_waiting
        drop_answer_units(self.queue)
        return spoke
