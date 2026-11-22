import asyncio
import time
from typing import TYPE_CHECKING, Literal

from jarvis.brain.exchange import Exchange
from jarvis.contracts import Heard, Injection, Thought
from jarvis.turns.answer_queue import drop_answer_units

if TYPE_CHECKING:
    from jarvis.turns.riders import Rider

ReplyState = Literal["early", "live", "withdrawn"]
ReplyOutcome = Literal["words", "tool", "nothing", "ended"]


def words(heard: Heard) -> str:
    """Returns the words of every run of `heard`, in spoken order."""
    return " ".join(run.text for run in heard.runs)


class Reply:
    """One generation of System 1: the reply to a turn, an injection or the words heard at a pause.

    An `early` reply answers the words heard at a pause: its said lines stay out of the
    conversation's lines, its tool calls wait on `hold`, and its events wait in `queue` until
    the commit adopts it (`live`) or withdraws it (`withdrawn`). Every other reply is `live`
    from the start. `generating` is true while a query of the reply streams, `steers` holds
    the injections that cut it, and `cut` marks a query an interrupt or a withdrawal cut.

    `ready` is set once an early reply knows what it does, and `outcome` names it: `words` when
    its first answer sentence carries speech, `nothing` when that sentence is `<|nothing|>`,
    `tool` when it reaches a held tool call first, and `ended` when its run ends with neither,
    on an error or a cut. A withdrawn reply leaves `ready` as it stands.

    `exchange` holds the lines of the reply, `words` the heard words an early reply answers,
    `audio_end_ts` the time of the last audio sample they cover, and `conversation_id` the
    conversation the reply was started in. `started_ts` is the monotonic time the reply
    started. `queue` holds an early reply's events, then the end marker. `hold` resolves true
    at adoption and false at withdrawal. `speech` holds the turn's speech lines, `thoughts` the
    thoughts the early query takes, `riders` the items that ride with it, `streaming` marks a
    query sent to the session, `reached` marks its first stream event, and `task` is the early
    reply's run.
    """

    def __init__(
        self,
        exchange: Exchange,
        conversation_id: str | None,
        state: ReplyState,
        words: str = "",
        audio_end_ts: float = 0.0,
    ):
        self.exchange = exchange
        self.conversation_id = conversation_id
        self.state: ReplyState = state
        self.words = words
        self.audio_end_ts = audio_end_ts
        self.started_ts = time.monotonic()
        self.queue: asyncio.Queue[object] = asyncio.Queue()
        self.hold: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.speech: list[str] = []
        self.thoughts: list[Thought] = []
        self.riders: list[Rider] = []
        self.streaming = False
        self.reached = False
        self.task: asyncio.Task[None] | None = None
        self.generating = False
        self.steers: list[Injection] = []
        self.cut = False
        self.ready = asyncio.Event()
        self.outcome: ReplyOutcome | None = None

    @property
    def deferred(self) -> bool:
        """Returns whether the reply's said lines stay out of the conversation's lines."""
        return self.state != "live"

    def adopt(self):
        """Moves an early reply to `live` and resolves `hold` true when it is open."""
        self.state = "live"
        if not self.hold.done():
            self.hold.set_result(True)

    def withdraw(self):
        """Moves an early reply to `withdrawn` and resolves `hold` false when it is open."""
        self.state = "withdrawn"
        if not self.hold.done():
            self.hold.set_result(False)

    def mark_ready(self, outcome: ReplyOutcome):
        """Sets `ready` with `outcome` while the reply is early and `ready` is clear."""
        if self.state == "early" and not self.ready.is_set():
            self.outcome = outcome
            self.ready.set()

    def drop_units(self):
        """Removes every answer sentence waiting in `queue` and keeps its other items."""
        drop_answer_units(self.queue)
