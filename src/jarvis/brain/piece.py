import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from jarvis.brain.reply import Reply
from jarvis.contracts import Heard


@dataclass
class Piece:
    """The words heard since the previous piece of an utterance, waiting to reach System 1.

    `heard` holds the new words as speaker runs, `audio_end_ts` the time of the last audio sample
    they cover, `on_act` the callback that names the turn an act answers, and `future` resolves
    with the `Reply` that carries the piece once it is sent.
    """

    heard: Heard
    utterance_id: str
    audio_end_ts: float
    on_act: Callable[[], str | None]
    future: asyncio.Future[Reply]
