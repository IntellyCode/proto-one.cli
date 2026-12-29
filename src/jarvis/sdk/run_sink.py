from typing import Protocol

from jarvis.contracts.records.sdk_run_record import SdkRunRecord


class RunSink(Protocol):
    """Durable store of finished SDK runs."""

    async def record(self, run: SdkRunRecord) -> None:
        """Stores one finished run."""
        ...
