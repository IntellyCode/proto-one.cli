from typing import Protocol

from jarvis.contracts.literals import Role
from jarvis.contracts.records.sdk_run_record import SdkRunRecord


class RunSink(Protocol):
    """Durable store of finished SDK runs and the spending they add up to."""

    async def record(self, run: SdkRunRecord) -> None:
        """Stores one finished run."""
        ...

    async def spent_today(self, role: Role) -> float:
        """Returns the USD spent by `role` since local midnight."""
        ...
