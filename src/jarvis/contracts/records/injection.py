from pydantic import BaseModel

from jarvis.contracts.literals import InjectionKind


class Injection(BaseModel):
    """Signal lines handed to System 1 between the owner's turns.

    `lines` are the rendered signal lines. `source_ref` is the task id, thought id or heartbeat
    tick id the injection comes from.
    """

    kind: InjectionKind
    lines: list[str]
    source_ref: str
