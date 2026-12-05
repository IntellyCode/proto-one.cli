from pydantic import BaseModel


class RunResult(BaseModel):
    """The outcome of one query: session, turn count, estimated cost, final text, context size.

    `context_tokens` is the context of the query's last model call, its input plus cache-read
    plus cache-creation tokens; it is None when the query reports no usage. `input_tokens`,
    `cache_read_tokens` and `cache_creation_tokens` are that call's three parts, None under the
    same condition. `output_tokens` is the output of the whole query, thinking and text across
    its model calls, None under the same condition.
    """

    session_id: str
    num_turns: int
    cost_usd: float | None
    stop_reason: str | None
    subtype: str = "success"
    is_error: bool
    result: str | None
    context_tokens: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
