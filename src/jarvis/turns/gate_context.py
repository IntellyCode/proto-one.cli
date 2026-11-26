from pydantic import BaseModel

from jarvis.contracts import TurnState


class GateContext(BaseModel):
    """The situation a speech proposal is judged in.

    `delivered_refs` is the ledger of source refs already spoken.
    """

    state: TurnState
    delivered_refs: set[str]
