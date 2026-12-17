import asyncio
import time
from typing import TYPE_CHECKING, Literal

from jarvis.audio.sentence_count import ends_in_stop
from jarvis.brain.exchange import Exchange
from jarvis.contracts import AnswerUnit, Heard, ToolAnswered, ToolCalled
from jarvis.ids import new_id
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


def join_heard(parts: list[Heard]) -> Heard:
    """Returns the runs of `parts` as one `Heard`, in order.

    A run that ends in one full stop and is followed by a run that starts with a lowercase letter
    drops that full stop: the transcriber split one sentence at a pause.
    """
    runs = [run.model_copy() for part in parts for run in part.runs]
    for before, after in zip(runs, runs[1:], strict=False):
        if ends_in_stop(before.text) and after.text[:1].islower():
            before.text = before.text.rstrip()[:-1]
    return Heard(runs=runs)


class Reply:
    """One generation of System 1: the reply to a turn, an injection or the pieces heard at pauses.

    A `listening` reply answers the pieces of one utterance: its events wait in `queue`, and its
    said lines join the conversation's lines when a release plays them. `mind()` moves it to
    `live` and streams its units; `yield_floor()` returns it to `listening`. Every other reply is
    `live` from the start. `generating` is true while a query of the reply streams, and `cut`
    marks a query an interrupt cut.

    `ready` is set once the reply knows what it does with the latest piece it carries, and
    `outcome` names it: `words` when its first answer sentence carries speech, `nothing` when
    that sentence is `<|nothing|>`, `tool` when it reaches a tool call first, and `ended` when
    its run ends with neither, on an error or a cut. `utterance_id` names the utterance whose
    latest piece the reply carries, `audio_end_ts` the time of the last audio sample the pieces
    cover, and `conversation_id` the conversation the reply was started in.

    `gen` is the generation's id, a `G-` identifier. `exchange` holds the lines of the reply.
    `queue` holds the events, then the end marker.
    `released` holds the texts of the units a release yielded. `riders` are the items the
    reply's first query takes, `streaming` marks a query sent to the session, `reached`
    marks its first stream event, `task` is the reply's run, and `consuming` marks a release in
    progress. `started_ts` is the monotonic time the reply started. `abandoned` marks a reply
    dropped before its query reached the session, `finished` its run's end, `settled` that its
    units were released or superseded, `closed` that its exchange ended, `carried_riders` that
    its opening query carried riders, and `listened` that it began as a listening reply. `played`
    marks that its audio started playing, and `opened` that its query carries a reflex opener.
    `decide(committed)` settles once whether the reply's turn commits: True when `mind()` releases
    it and from the start for a `live` reply, False when a later piece or a cut replaces it.
    `cleared()` waits for that verdict; a tool call of the reply runs on True and is denied on
    False. A False verdict empties `tool_events`.

    `sent` is the text of the reply's latest query as the session received it, `anchor` the
    session's transcript point when that query started, `said_ids` the assistant turn ids whose
    `[Said aloud]` lines its turn context carried, and `tool_events` hold the events of its tool
    calls until its verdict.
    `since_anchor` holds every message text sent to the session after the reply's anchor, the
    reply's own `sent` last; the reply's query continues the list of the query before it while the
    anchor stays the same. `speech_from` and `speech_to` are the speech ledger's marks around the
    lines the reply's query opened, `speech_to` set when the query ends.
    `prefix` is the text of a superseded reply's query that this reply's query repeats ahead of
    its own lines, on a session rewound past that reply.
    `since` is the owner's whole utterance so far, every piece since the anchor.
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
        self.riders: list[Rider] = []
        self.released: list[str] = []
        self.streaming = False
        self.reached = False
        self.consuming = False
        self.task: asyncio.Task[None] | None = None
        self.generating = False
        self.cut = False
        self.abandoned = False
        self.finished = False
        self.settled = False
        self.closed = False
        self.carried_riders = False
        self.listened = state == "listening"
        self.sent = ""
        self.anchor: tuple[str, str] | None = None
        self.since_anchor: list[str] = []
        self.speech_from = 0
        self.speech_to: int | None = None
        self.said_ids: list[str] = []
        self.tool_events: list[ToolCalled | ToolAnswered] = []
        self.prefix = ""
        self.since = Heard(runs=[])
        self.played = False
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
