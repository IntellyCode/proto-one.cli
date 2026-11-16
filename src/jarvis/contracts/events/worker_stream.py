from typing import ClassVar

from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import WorkerStreamKind


class WorkerStream(Event):
    """One entry of a worker task's stream, as the worker view shows it.

    `kind` is `prompt` for a query sent to the worker (its brief, a message, an answer), `text`
    for the worker's own text, `call` for a tool call as its step line, `result` for a tool
    result in its compact form, `question` for a question the worker put through `think`, and
    `agent` for a sub-agent the worker launched, with the sub-agent's description as `text`.
    `seq` numbers the entries of one task from 1. `is_error` marks a failed tool result.
    `agent` names the sub-agent an entry belongs to by the id of the call that launched it, and
    is `None` for the worker's own entries.
    """

    lossy: ClassVar[bool] = True

    task_id: str
    core: str | None
    seq: int
    kind: WorkerStreamKind
    text: str
    is_error: bool = False
    agent: str | None = None
