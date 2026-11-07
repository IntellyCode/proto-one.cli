from jarvis.contracts.events.event import Event


class ConversationEnded(Event):
    """The end of a conversation."""

    conversation_id: str
    started_ts: float
    ended_ts: float
    n_turns: int
