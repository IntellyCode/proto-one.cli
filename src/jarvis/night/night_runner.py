import asyncio
import time
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.contracts import TaskRequest, WorkerTaskRecord
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.ids import new_id
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.task_store import TaskStore
from jarvis.night.briefing_writer import BriefingWriter
from jarvis.personality.time_sense import TimeSense

POLL_S = 30.0
MAX_POLLS = 24 * 3600 // 30
ENDED = ("done", "failed", "cancelled")

NIGHT_QUESTION = (
    "Think this question over tonight, the way a person sleeps on it: {question}\n"
    "Read what bears on it in your folder, and on the web where that helps; weigh what you "
    "find; and come back with your best answer, the reasons for it, its sources, and what "
    "stays open."
)
NIGHT_DONE = "An answer with its reasons and sources, and the points that stay open."


class NightRunner:
    """Starts the night questions as workers and writes the briefing once they finish.

    `pursue()` (a daily maintenance job) starts one read-only research worker per open night
    question, holds its result until asked, links the question to its task and queues the
    night for `run()`. `run()` waits until every task of a queued night has ended or quiet
    hours have ended, then has the writer write that day's briefing.
    """

    def __init__(
        self,
        intentions: IntentionStore,
        tasks: TaskStore,
        submit: Callable[[TaskRequest], Awaitable[WorkerTaskRecord]],
        writer: BriefingWriter,
        quiet: QuietHours,
        time: TimeSense,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._intentions = intentions
        self._tasks = tasks
        self._submit = submit
        self._writer = writer
        self._quiet = quiet
        self._time = time
        self._clock = clock
        self._sleep = sleep
        self._nights: asyncio.Queue[tuple[str, list[str]]] = asyncio.Queue()

    async def pursue(self) -> None:
        """Starts one read-only research worker per open night question and queues the night."""
        now = self._clock()
        day = self._time.local(now).date().isoformat()
        task_ids = []
        for intention in await self._intentions.night():
            record = await self._submit(
                TaskRequest(
                    task_id=new_id("K"),
                    conversation_id=None,
                    origin_turn_id=intention.turn_id,
                    question=NIGHT_QUESTION.format(question=intention.text),
                    kind="research",
                    effort="medium",
                    created_ts=now,
                    started_by="quick",
                    said=intention.text,
                    done_when=NIGHT_DONE,
                    cwd=None,
                    writes=[],
                    deliver="on_ask",
                )
            )
            await self._intentions.attach_task(intention.intention_id, record.task_id, now)
            task_ids.append(record.task_id)
        self._nights.put_nowait((day, task_ids))
        logger.info("Night questions started: {}", task_ids)

    async def run(self) -> None:
        """Writes each queued night's briefing once its tasks end or quiet hours end."""
        while True:
            day, task_ids = await self._nights.get()
            await self._wait(task_ids)
            await self._writer.write(day, task_ids, self._clock())

    async def _wait(self, task_ids: list[str]) -> None:
        if not task_ids:
            return
        for _ in range(MAX_POLLS):
            if await self._ended(task_ids):
                return
            if not self._quiet.contains(self._time.local(self._clock())):
                return
            await self._sleep(POLL_S)

    async def _ended(self, task_ids: list[str]) -> bool:
        for task_id in task_ids:
            task = await self._tasks.get(task_id)
            if task is not None and task.status not in ENDED:
                return False
        return True
