import asyncio
import time

from jarvis.brain.exchange import Exchange
from jarvis.contracts import Heard, Thought


def words(heard: Heard) -> str:
    """Returns the words of every run of `heard`, in spoken order."""
    return " ".join(run.text for run in heard.runs)


class EarlyReply:
    """System 1's reply started at a pause, held until the commit adopts or withdraws it.

    `words` are the heard words the reply answers, `audio_end_ts` the time of the last audio
    sample they cover, and `conversation_id` the conversation it was started in. `started_ts` is
    the monotonic time the reply started. `queue` holds the reply's events, then the end marker.
    `hold` resolves true at adoption and false at withdrawal; the reply's tool calls wait for it.
    `speech` holds the turn's speech lines, `thoughts` the thoughts the early query takes,
    `exchange` the lines of the reply, `streaming` marks a query sent to the session, and
    `adopted` and `withdrawn` mark the commit's decision.
    """

    def __init__(
        self,
        words: str,
        conversation_id: str | None,
        exchange: Exchange,
        audio_end_ts: float,
    ):
        self.words = words
        self.conversation_id = conversation_id
        self.exchange = exchange
        self.audio_end_ts = audio_end_ts
        self.started_ts = time.monotonic()
        self.queue: asyncio.Queue[object] = asyncio.Queue()
        self.hold: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.speech: list[str] = []
        self.thoughts: list[Thought] = []
        self.streaming = False
        self.adopted = False
        self.withdrawn = False
        self.task: asyncio.Task[None] | None = None
