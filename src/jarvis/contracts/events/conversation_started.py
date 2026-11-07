from jarvis.contracts.events.event import Event


class ConversationStarted(Event):
    """The start of a conversation."""

    conversation_id: str
