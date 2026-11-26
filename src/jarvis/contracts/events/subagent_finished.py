from typing import Literal

from jarvis.contracts.events.event import Event


class SubagentFinished(Event):
    """A background subagent of System 1 ended; `summary` holds its report.

    `source_ref` names the finished work in the injection that delivers System 1's reply to it.
    `reply_waits` is true when System 1 wrote that reply by itself as the subagent ended and the
    reply waits for the floor; it is false when the subagent ended inside a running reply, which
    carries the report.
    """

    task_id: str
    status: Literal["completed", "failed", "stopped", "killed"]
    summary: str
    source_ref: str
    reply_waits: bool
