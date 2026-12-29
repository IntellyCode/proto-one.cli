from jarvis.contracts.events.event import Event


class ToolCalled(Event):
    """A tool call of System 1, as it is issued.

    `reply_id` names the reply the call belongs to, `call_id` is the tool-use id the result
    carries, `name` the tool's name without the `mcp__jarvis__` prefix and `args` the call's input
    as one JSON text.
    """

    reply_id: str
    call_id: str
    name: str
    args: str
