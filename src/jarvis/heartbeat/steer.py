from typing import Literal

from pydantic import BaseModel

from jarvis.heartbeat.steer_read import SteerRead


class Steer(BaseModel):
    """A curiosity steer: an open or closed intention of kind `curiosity`, its strength and reads.

    `subject` is the idea, a topic in words or the absolute path of a folder. `weight` is the
    strength at the time it was read, from 0 to 1. `total_reads` and `on_idea_reads` count every
    read the steer chose and the ones on its idea, and `reads` holds the newest of them. `closed`
    is `faded`, `dry` or `dropped` once it closed at `closed_ts`, and None while it stands.
    """

    intention_id: str
    subject: str
    created_ts: float
    weight: float
    reads: list[SteerRead]
    total_reads: int
    on_idea_reads: int
    closed: Literal["faded", "dry", "dropped"] | None = None
    closed_ts: float | None = None
