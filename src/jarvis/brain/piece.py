import asyncio
from dataclasses import dataclass

from jarvis.audio.sentence_count import ends_in_stop
from jarvis.brain.reply import Reply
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
    runs = [run.model_copy() for piece in batch for run in piece.heard.runs]
    for before, after in zip(runs, runs[1:], strict=False):
        if ends_in_stop(before.text) and after.text[:1].islower():
            before.text = before.text.rstrip()[:-1]
    return Heard(runs=runs)
