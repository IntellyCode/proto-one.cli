from typing import Literal

from pydantic import BaseModel

from jarvis.reflex.phrase import Phrase

Family = Literal["done", "wait", "now", "silence"]


class HeadClass(BaseModel):
    """One head class: its promise `family` and its opener `phrases`.

    A class of family `silence` has no phrases and opens no reply.
    """

    family: Family
    phrases: list[Phrase] = []
