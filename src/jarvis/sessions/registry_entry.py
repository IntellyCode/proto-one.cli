from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROC_START_FORMAT = "%a %b %d %H:%M:%S %Y"


class RegistryEntry(BaseModel):
    """The fields the bridge reads from one `<pid>.json` file of the session registry."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    pid: int
    session_id: str = Field(alias="sessionId")
    cwd: str
    kind: Literal["interactive", "bg"]
    entrypoint: str
    status: Literal["idle", "busy", "waiting"]
    waiting_for: str | None = Field(default=None, alias="waitingFor")
    socket_path: str | None = Field(default=None, alias="messagingSocketPath")
    name: str | None = None
    version: str
    peer_protocol: Literal[1] = Field(alias="peerProtocol")
    proc_start: str = Field(alias="procStart")
    status_updated_at: int | None = Field(default=None, alias="statusUpdatedAt")

    @field_validator("proc_start")
    @classmethod
    def _parses_as_a_date(cls, value: str) -> str:
        datetime.strptime(" ".join(value.split()), PROC_START_FORMAT)
        return value

    @property
    def started(self) -> datetime:
        """The process start time."""
        return datetime.strptime(" ".join(self.proc_start.split()), PROC_START_FORMAT)
