from pydantic import BaseModel

from jarvis.sleep.op_decision import OpDecision


class MemoryOpsBatch(BaseModel):
    """The reply to the second query of a sleep pass: one decision per candidate with neighbours."""

    decisions: list[OpDecision]
