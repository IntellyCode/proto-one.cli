from jarvis.contracts.events.event import Event
from jarvis.contracts.records.thought import Thought


class ThoughtPassed(Event):
    """A thought System 2 passed to System 1."""

    thought: Thought
