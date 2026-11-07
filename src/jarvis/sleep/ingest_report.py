from pydantic import BaseModel


class IngestReport(BaseModel):
    """The outcome of one sleep pass over a conversation.

    `counts` maps `<kind>.<op>` to the number of memory ops of that kind and op. A pass refused by
    the daily budget has `ingested` false and empty counts.
    """

    conversation_id: str
    ingested: bool
    counts: dict[str, int]
    cost_usd: float | None
    duration_s: float
