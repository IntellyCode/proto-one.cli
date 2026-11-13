import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.contracts import TaskRequest, WorkerTaskRecord
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.task_store import TaskStore
from jarvis.night.briefing_store import BriefingStore
from jarvis.night.briefing_writer import BriefingWriter
from jarvis.night.night_runner import NightRunner
from jarvis.night.night_tools import NightTools
from jarvis.personality.time_sense import TimeSense


class Night:
    """Night questions, the morning briefing and their tools.

    `pursue` starts the night's workers as the daily job, `run` waits for them and writes the
    briefing, `ready` offers an unheard briefing once, and `tools` returns System 1's two tools.
    """

    def __init__(
        self,
        database: Database,
        tasks: TaskStore,
        heartbeats: HeartbeatLog,
        submit: Callable[[TaskRequest], Awaitable[WorkerTaskRecord]],
        quiet: QuietHours,
        time: TimeSense,
        conversation: Callable[[], tuple[str | None, str | None]],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._briefings = BriefingStore(database)
        self._intentions = IntentionStore(database)
        self._time = time
        self._clock = clock
        self._conversation = conversation
        writer = BriefingWriter(self._briefings, heartbeats, tasks, self._intentions, time)
        self._runner = NightRunner(
            self._intentions,
            tasks,
            submit,
            writer,
            quiet,
            time,
            clock=clock,
            sleep=sleep,
        )

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the night tools."""
        return NightTools(
            self._intentions, self._briefings, self._conversation, self._clock
        ).tools

    async def pursue(self) -> None:
        """Starts the night's workers as the daily maintenance job."""
        await self._runner.pursue()

    async def run(self) -> None:
        """Writes each night's briefing once its workers end or quiet hours end."""
        await self._runner.run()

    async def ready(self, now: float) -> str | None:
        """Returns the offer line for today's unheard briefing once, then None."""
        day = self._time.local(now).date().isoformat()
        briefing = await self._briefings.get(day)
        if briefing is None or briefing.read_ts is not None:
            return None
        if await self._briefings.offer(day, now):
            return f"the briefing for {day} is ready and unheard"
        return None
