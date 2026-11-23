import asyncio
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from jarvis.brain.exchange import Exchange
from jarvis.contracts import AnswerUnit, Heard, Injection, Thought
from jarvis.signals.reply_reader import NOTHING
from jarvis.turns.answer_queue import drop_answer_units

if TYPE_CHECKING:
    from jarvis.turns.riders import Rider

ReplyState = Literal["listening", "live"]
ReplyOutcome = Literal["words", "tool", "nothing", "ended"]
YIELDED = object()


def words(heard: Heard) -> str:
    """Returns the words of every run of `heard`, in spoken order."""
    return " ".join(run.text for run in heard.runs)


class Reply:
    """One generation of System 1: the reply to a turn, an injection or the pieces heard at pauses.

    A `listening` reply answers the pieces of one utterance: its events wait in `queue`, and its
    said lines join the conversation's lines when a release plays them. `mind()` moves it to
    `live` and streams its units; `yield_floor()` returns it to `listening`. Every other reply is
    `live` from the start. `generating` is true while a query of the reply streams, `steers`
    holds the injections that cut it, and `cut` marks a query an interrupt cut.

    `ready` is set once the reply knows what it does with the latest piece it carries, and
    `outcome` names it: `words` when its first answer sentence carries speech, `nothing` when
    that sentence is `<|nothing|>`, `tool` when it reaches a tool call first, and `ended` when
    its run ends with neither, on an error or a cut. A piece appended to the generation clears
    both. `utterance_id` names the utterance whose latest piece the reply carries, `on_act` the
    callback that names the turn an act answers, `audio_end_ts` the time of the last audio
    sample the pieces cover, and `conversation_id` the conversation the reply was started in.

    `exchange` holds the lines of the reply. `queue` holds the events, then the end marker.
    `released` holds the texts of the units a release yielded. `thoughts` and `riders` are the
    items the reply's first query takes, `streaming` marks a query sent to the session, `reached`
    marks its first stream event, `task` is the reply's run, and `consuming` marks a release in
    progress. `started_ts` is the monotonic time the reply started. `abandoned` marks a reply
    dropped before its query reached the session, `finished` its run's end, `settled` that its
    units were released or superseded, `closed` that its exchange ended, `carried_riders` that
    its opening query carried riders, and `listened` that it began as a listening reply.
    """

    def __init__(
        self,
        exchange: Exchange,
        conversation_id: str | None,
        state: ReplyState,
        utterance_id: str | None = None,
        audio_end_ts: float = 0.0,
    ):
        self.exchange = exchange
        self.conversation_id = conversation_id
        self.state: ReplyState = state
        self.utterance_id = utterance_id
        self.audio_end_ts = audio_end_ts
        self.on_act: Callable[[], str | None] | None = None
        self.started_ts = time.monotonic()
        self.queue: asyncio.Queue[object] = asyncio.Queue()
        self.thoughts: list[Thought] = []
        self.riders: list[Rider] = []
        self.released: list[str] = []
        self.streaming = False
        self.reached = False
        self.consuming = False
        self.task: asyncio.Task[None] | None = None
        self.generating = False
        self.steers: list[Injection] = []
        self.cut = False
        self.abandoned = False
        self.finished = False
        self.settled = False
        self.closed = False
        self.carried_riders = False
        self.listened = state == "listening"
        self.ready = asyncio.Event()
        self.outcome: ReplyOutcome | None = None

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

    def piece(self, utterance_id: str | None, audio_end_ts: float):
        """Starts a new piece: `ready` and `outcome` clear and the utterance names move on."""
        self.utterance_id = utterance_id
        self.audio_end_ts = audio_end_ts
        self.ready.clear()
        self.outcome = None

    def supersede(self) -> bool:
        """Removes every answer unit waiting in `queue`; returns whether any carried speech."""
        spoke = self.speech_waiting
        drop_answer_units(self.queue)
        return spoke

    def drop_units(self):
        """Removes every answer sentence waiting in `queue` and keeps its other items."""
        drop_answer_units(self.queue)

    def forget_yield(self):
        """Removes the yield markers waiting in `queue` and keeps its other items."""
        kept = []
        while not self.queue.empty():
            item = self.queue.get_nowait()
            if item is not YIELDED:
                kept.append(item)
        for item in kept:
            self.queue.put_nowait(item)
