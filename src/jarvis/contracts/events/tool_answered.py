from jarvis.contracts.events.event import Event


class ToolAnswered(Event):
    """The result of a tool call of System 1.

    `reply_id` names the reply and `call_id` the call, `result` is the result text with whitespace
    runs joined to single spaces and `failed` marks a failed call.
    """

    reply_id: str
    call_id: str
    result: str
    failed: bool
