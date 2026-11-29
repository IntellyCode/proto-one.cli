from jarvis.contracts.events.event import Event


class ToolAnswered(Event):
    """The result of a tool call of System 1.

    `call_id` names the call, `result` is the result text with whitespace runs joined to single
    spaces and `failed` marks a failed call.
    """

    call_id: str
    result: str
    failed: bool
