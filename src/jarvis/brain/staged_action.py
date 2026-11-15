from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict


class StagedAction(BaseModel):
    """A send or delete held for the owner's answer.

    `readback` is the exact text read back to him, `staged_ts` the epoch second the gate staged
    it, and `run` the call that performs the action and returns one result line. `task_id` is the
    task that staged it and `core` that task's display name; `question_id` is the id of the
    question the gate currently puts to System 1 for it, and `put_ts` the epoch second the gate
    first put a question for it. `read_turn_id` is the System 1 turn that spoke the action's
    latest delivered question, `read_ts` that turn's start, and `read_question_id` the question
    it spoke. Each of these holds None until its moment. `reoffered` says whether the gate
    offered an unheard question once more.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    action_id: str
    readback: str
    staged_ts: float
    run: Callable[[], Awaitable[str]]
    task_id: str | None = None
    question_id: str | None = None
    core: str | None = None
    put_ts: float | None = None
    read_turn_id: str | None = None
    read_ts: float | None = None
    read_question_id: str | None = None
    reoffered: bool = False
