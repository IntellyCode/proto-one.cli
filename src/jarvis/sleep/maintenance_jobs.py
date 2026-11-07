from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jarvis.contracts import ConversationRecord

type Pending = Callable[[], Awaitable[list[ConversationRecord]]]


@dataclass
class MaintenanceJobs:
    """The jobs of each maintenance tier, run in list order.

    Each `end` entry pairs the query of the conversations a job awaits, such as
    `ConversationStore.pending_ingest`, with the job, which takes one conversation id; the jobs of
    the other tiers take no argument.
    """

    end: list[tuple[Pending, Callable[[str], Awaitable[Any]]]]
    light: list[Callable[[], Awaitable[Any]]]
    long: list[Callable[[], Awaitable[Any]]]
    daily: list[Callable[[], Awaitable[Any]]]
    weekly: list[Callable[[], Awaitable[Any]]]
