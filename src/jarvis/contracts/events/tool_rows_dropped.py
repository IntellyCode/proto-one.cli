from jarvis.contracts.events.event import Event


class ToolRowsDropped(Event):
    """The tool calls of a reply that left System 1's session, as it was rewound.

    `call_ids` name the calls whose rows leave the transcript.
    """

    call_ids: list[str]
