import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from loguru import logger

from jarvis.contracts import ConversationRecord
from jarvis.people.guest_retention import GuestRetention

type Pending = Callable[[], Awaitable[list[ConversationRecord]]]


@dataclass
class MaintenanceJobs:
    """The jobs of each maintenance tier, run in list order.

    Each `end` entry pairs the query of the conversations a job awaits, such as
    `ConversationStore.pending_ingest`, with the job, which takes one conversation id; the jobs of
    the other tiers take no argument. `retire_guests` is the nightly job that runs `retention`;
    the wiring lists it in `daily`.
    """

    end: list[tuple[Pending, Callable[[str], Awaitable[Any]]]]
    light: list[Callable[[], Awaitable[Any]]]
    long: list[Callable[[], Awaitable[Any]]]
    daily: list[Callable[[], Awaitable[Any]]]
    weekly: list[Callable[[], Awaitable[Any]]]
    retention: GuestRetention

    async def drain_end(self) -> None:
        """Runs each end job over the conversations its paired query returns."""
        for pending, job in self.end:
            for record in await pending():
                name = f"{job.__qualname__} over {record.conversation_id}"
                await _attempt(name, job(record.conversation_id))

    async def retire_guests(self) -> None:
        """Deletes the guests silent since the retention horizon."""
        await self.retention.run(time.time())


async def _attempt(name: str, step: Awaitable[Any]) -> bool:
    """Awaits `step`, logging a failure under `name` and returning whether it completed."""
    try:
        await step
    except Exception:
        logger.exception("{} failed", name)
        return False
    return True
