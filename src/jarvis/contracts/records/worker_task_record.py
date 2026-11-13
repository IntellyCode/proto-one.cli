from jarvis.contracts.literals import TaskStatus
from jarvis.contracts.records.evidence import Evidence
from jarvis.contracts.records.place_note import PlaceNote
from jarvis.contracts.records.task_request import TaskRequest


class WorkerTaskRecord(TaskRequest):
    """A task request with its lifecycle and result, as stored in the `worker_tasks` table.

    `core` is the display name of a running task ("Core 1"); the table leaves it out.

    `evidence` lists the quotes the result rests on, `evidence_note` gives the line that reports
    how many of them were found in their files, and `evidence_misses` lists the quotes the check
    missed. `places` lists the folders and files the worker noted with what each holds. `held`
    is True while the result waits for the owner to ask.
    """

    status: TaskStatus
    started_ts: float | None
    finished_ts: float | None
    speech: str | None
    detail: str | None
    sources: list[str]
    cost_usd: float | None
    error: str | None
    injected_ids: list[str]
    gisted_ts: float | None = None
    core: str | None = None
    evidence: list[Evidence] = []
    evidence_note: str | None = None
    evidence_misses: list[str] = []
    places: list[PlaceNote] = []
    held: bool = False
