from jarvis.contracts.events.event import Event
from jarvis.contracts.records.agent_question import AgentQuestion


class AgentAsked(Event):
    """An agent called `escalate` with `question`."""

    agent_id: str
    name: str
    question: AgentQuestion
