from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.records.gist_draft import GistDraft


class HeartbeatRecord(BaseModel):
    """One heartbeat tick, as stored in the `heartbeat_log` table."""

    tick_id: str
    tick_type: Literal["wiki_read"]
    ts: float
    page: str | None
    outcome: Literal["quiet", "finding", "aborted"]
    summary: str | None
    question: str | None
    importance: int | None
    proposal_id: str | None
    cost_usd: float | None
    ingested: bool = False
    gist: GistDraft | None = None
    gist_ingested: bool = False
    prediction_id: str | None = None
    appraisal_id: str | None = None
