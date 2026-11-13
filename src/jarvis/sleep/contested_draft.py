from typing import NamedTuple

from jarvis.contracts import Memory
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.stance_draft import StanceDraft

BATCH_PREFIX = "D-"

type Draft = FactDraft | StanceDraft


class ContestedDraft(NamedTuple):
    """One draft contested by a stored neighbour or by an earlier draft of the same batch."""

    index: int
    draft: Draft
    stored: list[Memory]
    batch: list[int]
