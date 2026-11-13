from loguru import logger

from jarvis.contracts import Briefing
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.task_store import TaskStore
from jarvis.night.briefing_store import BriefingStore
from jarvis.personality.time_sense import TimeSense

DAY_S = 86_400.0


class BriefingWriter:
    """Writes one day's briefing from the facts of the night.

    The briefing lists the heartbeat's findings and quiet reads since the last briefing, the
    night questions' results, and the intentions due that day.
    """

    def __init__(
        self,
        store: BriefingStore,
        heartbeats: HeartbeatLog,
        tasks: TaskStore,
        intentions: IntentionStore,
        time: TimeSense,
    ) -> None:
        self._store = store
        self._heartbeats = heartbeats
        self._tasks = tasks
        self._intentions = intentions
        self._time = time

    async def write(self, day: str, task_ids: list[str], now: float) -> Briefing:
        """Writes and stores the briefing of `day` from the facts at `now`."""
        latest = await self._store.latest()
        since = now - DAY_S if latest is None else latest.created_ts
        ticks = await self._heartbeats.since(since)
        lines = [f"Briefing for {day}."]
        for tick in ticks:
            if tick.outcome == "finding":
                lines.append(f"Read {tick.page}: {tick.summary}")
        quiet = sum(1 for tick in ticks if tick.outcome == "quiet")
        if quiet:
            lines.append(f"{quiet} more pages read with nothing new.")
        for task_id in task_ids:
            task = await self._tasks.get(task_id)
            if task.status == "done":
                lines.append(
                    f'Thought over "{task.said}": {task.speech} (task {task.task_id})'
                )
            elif task.status == "failed":
                lines.append(f'Thought over "{task.said}": it failed: {task.error}')
            else:
                lines.append(
                    f'Thought over "{task.said}": still running (task {task.task_id})'
                )
        midnight = (
            self._time.local(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        )
        for intention in await self._intentions.due_between(midnight, midnight + DAY_S):
            lines.append(
                f"Due today at {self._time.local(intention.due_ts):%H:%M}: {intention.text}"
            )
        text = (
            "\n".join(lines)
            if len(lines) > 1
            else f"Briefing for {day}: a quiet night with nothing new."
        )
        briefing = Briefing(day=day, text=text, created_ts=now)
        await self._store.put(briefing)
        logger.info("Briefing written for {} ({} lines)", day, len(lines))
        return briefing
