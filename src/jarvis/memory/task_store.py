import json
import sqlite3
import time

from jarvis.contracts import WorkerTaskRecord
from jarvis.memory.database import Database

TASK_KIND = "answer"

TASK_COLUMNS = (
    "task_id",
    "conversation_id",
    "origin_turn_id",
    "question",
    "effort",
    "status",
    "created_ts",
    "started_ts",
    "finished_ts",
    "speech",
    "detail",
    "sources",
    "cost_usd",
    "error",
    "injected_ids",
    "gisted_ts",
    "started_by",
    "said",
    "done_when",
    "cwd",
    "writes",
    "deliver",
    "session_id",
    "round",
    "model",
    "evidence",
    "evidence_note",
    "evidence_misses",
    "places",
    "held",
    "owner_started",
    "screen",
    "worker_type",
    "persistent",
    "skills",
)

_UPDATED_COLUMNS = ", ".join(
    f"{column} = excluded.{column}" for column in TASK_COLUMNS if column != "task_id"
)
_UPSERT_SQL = (
    f"INSERT INTO worker_tasks ({', '.join(TASK_COLUMNS)}, kind) "
    f"VALUES ({', '.join(f':{column}' for column in TASK_COLUMNS)}, :kind) "
    f"ON CONFLICT(task_id) DO UPDATE SET {_UPDATED_COLUMNS}"
)


class TaskStore:
    """The `worker_tasks` table: every background task and its latest status."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def upsert(self, record: WorkerTaskRecord) -> None:
        """Stores `record`, updating the stored task with the same id in place.

        A stored task's `kind` stays as it was.
        """
        await self._database.run(
            lambda connection: connection.execute(
                _UPSERT_SQL,
                {
                    **record.model_dump(),
                    "kind": TASK_KIND,
                    "sources": json.dumps(record.sources),
                    "injected_ids": json.dumps(record.injected_ids),
                    "writes": json.dumps(record.writes),
                    "skills": json.dumps(record.skills),
                    "evidence": json.dumps([item.model_dump() for item in record.evidence]),
                    "evidence_misses": json.dumps(record.evidence_misses),
                    "places": json.dumps([place.model_dump() for place in record.places]),
                    "held": int(record.held),
                    "owner_started": int(record.owner_started),
                    "screen": int(record.screen),
                    "persistent": int(record.persistent),
                },
            )
        )

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the task with `task_id`, or None when it is absent."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM worker_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        )
        return None if row is None else _task(row)

    async def running(self) -> list[WorkerTaskRecord]:
        """Returns the queued and running tasks, oldest first."""
        return await self._select("status IN ('queued', 'running') ORDER BY created_ts")

    async def for_conversation(
        self, conversation_id: str, start_ts: float, end_ts: float
    ) -> list[WorkerTaskRecord]:
        """Returns the tasks of the conversation and those finished in `[start_ts, end_ts]`.

        The tasks are ordered by creation time, oldest first.
        """
        return await self._select(
            "conversation_id = ? OR finished_ts BETWEEN ? AND ? ORDER BY created_ts",
            (conversation_id, start_ts, end_ts),
        )

    async def finished_since(self, ts: float) -> list[WorkerTaskRecord]:
        """Returns the tasks finished after `ts`, in finishing order."""
        return await self._select("finished_ts > ? ORDER BY finished_ts", (ts,))

    async def type_uses(self) -> dict[str, float]:
        """Returns the latest task start of each skill, by slug.

        A task counts for every slug in its `skills` and for its `worker_type` of before skills.
        """
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT worker_type, skills, created_ts FROM worker_tasks"
            ).fetchall()
        )
        uses: dict[str, float] = {}
        for row in rows:
            slugs = json.loads(row["skills"])
            if row["worker_type"]:
                slugs.append(row["worker_type"])
            for slug in slugs:
                uses[slug] = max(uses.get(slug, 0.0), row["created_ts"])
        return uses

    async def ungisted_done(self) -> list[WorkerTaskRecord]:
        """Returns the done tasks whose `gisted_ts` is unset, in finishing order."""
        return await self._select("status = 'done' AND gisted_ts IS NULL ORDER BY finished_ts")

    async def mark_gisted(self, task_id: str) -> None:
        """Stamps the task with `task_id` as gisted now."""
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE worker_tasks SET gisted_ts = ? WHERE task_id = ?", (time.time(), task_id)
            )
        )

    async def held(self) -> list[WorkerTaskRecord]:
        """Returns the held tasks, oldest first."""
        return await self._select("held = 1 ORDER BY created_ts")

    async def session(self, task_id: str) -> str | None:
        """Returns the session id of the task with `task_id`, or None when it has none."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT session_id FROM worker_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        )
        return None if row is None else row["session_id"]

    async def _select(self, where: str, parameters: tuple = ()) -> list[WorkerTaskRecord]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM worker_tasks WHERE {where}", parameters
            ).fetchall()
        )
        return [_task(row) for row in rows]


def _task(row: sqlite3.Row) -> WorkerTaskRecord:
    return WorkerTaskRecord.model_validate(
        {
            **row,
            "sources": json.loads(row["sources"]),
            "injected_ids": json.loads(row["injected_ids"]),
            "writes": json.loads(row["writes"]),
            "skills": json.loads(row["skills"]),
            "evidence": json.loads(row["evidence"]),
            "evidence_misses": json.loads(row["evidence_misses"]),
            "places": json.loads(row["places"]),
            "held": bool(row["held"]),
            "owner_started": bool(row["owner_started"]),
            "screen": bool(row["screen"]),
            "persistent": bool(row["persistent"]),
        }
    )
