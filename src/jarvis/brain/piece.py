import asyncio
from dataclasses import dataclass

from jarvis.brain.reply import Reply, join_heard
from jarvis.contracts import Heard


@dataclass
class Piece:
    """The words heard since the previous piece of an utterance, waiting to reach System 1.

    `heard` holds the new words as speaker runs, `audio_end_ts` the time of the last audio sample
    they cover, and `future` resolves with the `Reply` that carries the piece.
    """

    heard: Heard
    utterance_id: str
    audio_end_ts: float
    future: asyncio.Future[Reply]


def batch_heard(batch: list[Piece]) -> Heard:
    """Returns the runs of the pieces of `batch` as one `Heard`, in order.

    A piece that ends in one full stop and is followed by a piece that starts with a lowercase
    letter drops that full stop: the transcriber split one sentence at a pause.
    """
    return join_heard([piece.heard for piece in batch])
