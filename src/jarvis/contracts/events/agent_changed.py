from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import AgentStatus


class AgentChanged(Event):
    """An agent's status changed; `running_count` is the number of agents starting or running."""

    agent_id: str
    status: AgentStatus
    running_count: int
