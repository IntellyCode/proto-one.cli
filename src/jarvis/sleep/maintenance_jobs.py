from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from loguru import logger

from jarvis.contracts import ConversationRecord

type Pending = Callable[[], Awaitable[list[ConversationRecord]]]


@dataclass
class MaintenanceJobs:
    """The jobs of each maintenance tier, run in insertion order.

    Each `end` entry pairs the query of the conversations a job awaits, such as
    `ConversationStore.pending_ingest`, with the job, which takes one conversation id. Each job
    of the other tiers takes no argument and is keyed by the stable name the progress record of
    its tier keeps. `worker_jobs` names the daily jobs that start workers; the shutdown run
    leaves them for the next start or slot. `day_jobs` names the daily jobs that cover the
    running day; the shutdown run leaves them unrecorded, so the slot run executes them again.
    `day_stale` takes the day the daily tier covers and returns whether that day's summary awaits
    a build or a rebuild; the shutdown run starts the daily tier only when it returns True.
    """

    end: list[tuple[Pending, Callable[[str], Awaitable[Any]]]]
    light: dict[str, Callable[[], Awaitable[Any]]]
    long: dict[str, Callable[[], Awaitable[Any]]]
    daily: dict[str, Callable[[], Awaitable[Any]]]
    weekly: dict[str, Callable[[], Awaitable[Any]]]
    worker_jobs: frozenset[str] = frozenset()
    day_jobs: frozenset[str] = frozenset()
    day_stale: Callable[[date], Awaitable[bool]] | None = None

    async def drain_end(self) -> None:
        """Runs each end job over the conversations its paired query returns."""
        for pending, job in self.end:
            for record in await pending():
                name = f"{job.__qualname__} over {record.conversation_id}"
                await attempt(name, job(record.conversation_id))


async def attempt(name: str, step: Awaitable[Any]) -> bool:
    """Awaits `step`, logging a failure under `name` and returning whether it completed."""
    try:
        await step
    except Exception:
        logger.exception("{} failed", name)
        return False
    return True
