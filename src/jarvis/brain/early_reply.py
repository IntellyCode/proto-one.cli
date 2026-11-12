import asyncio
import re

from jarvis.brain.exchange import Exchange
from jarvis.contracts import Heard, Thought

WORD = re.compile(r"[\w']+")


def words(heard: Heard) -> str:
    """Returns the words of every run of `heard`, in spoken order."""
    return " ".join(run.text for run in heard.runs)


def covers(source: str, heard: str) -> bool:
    """Returns whether the words of `source` begin with every word of `heard`, in order."""
    drafted = WORD.findall(source.lower())
    committed = WORD.findall(heard.lower())
    return drafted[: len(committed)] == committed


class EarlyReply:
    """System 1's reply started at a pause, held until the commit adopts or withdraws it.

    `words` are the heard words the reply answers and `conversation_id` the conversation it was
    started in. `queue` holds the reply's events, then the end marker. `hold` resolves true at
    adoption and false at withdrawal; the reply's tool calls wait for it. `speech` holds the
    turn's speech lines, `thoughts` the thoughts the early query takes, `exchange` the lines of
    the reply, `streaming` marks a query sent to the session, and `adopted` and `withdrawn` mark
    the commit's decision.
    """

    def __init__(self, words: str, conversation_id: str | None, exchange: Exchange):
        self.words = words
        self.conversation_id = conversation_id
        self.exchange = exchange
        self.queue: asyncio.Queue[object] = asyncio.Queue()
        self.hold: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.speech: list[str] = []
        self.thoughts: list[Thought] = []
        self.streaming = False
        self.adopted = False
        self.withdrawn = False
        self.task: asyncio.Task[None] | None = None
