from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict


class StagedAction(BaseModel):
    """A send held for the owner's answer.

    `readback` is the full text read back to him, `staged_ts` the epoch second the gate staged
    it, and `run` the call that performs the send and returns one result line.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    action_id: str
    readback: str
    staged_ts: float
    run: Callable[[], Awaitable[str]]
