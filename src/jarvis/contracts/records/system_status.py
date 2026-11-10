from pydantic import BaseModel

from jarvis.contracts.literals import SystemName, SystemPhase


class SystemStatus(BaseModel):
    """The startup or shutdown phase of one system.

    `system` is the name the system registered under; `detail` carries a failure reason or a
    note such as a usage pause; `took_s` is the time the phase took.
    """

    system: SystemName
    status: SystemPhase
    detail: str | None
    took_s: float | None
