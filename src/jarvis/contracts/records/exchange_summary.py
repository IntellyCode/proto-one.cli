from pydantic import BaseModel


class ExchangeSummary(BaseModel):
    """The summary of the tool calls of one fixed exchange.

    `ref` is the `turn_id` of the `ExchangeRecorded` event the summary belongs to, `ts` the
    event's time and `summary` the few sentences a Haiku call wrote on the tool calls.
    """

    ref: str
    conversation_id: str
    ts: float
    summary: str
