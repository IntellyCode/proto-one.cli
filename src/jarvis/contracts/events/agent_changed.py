from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import AgentStatus


class AgentChanged(Event):
    """An agent's status changed; `running_count` is the number of agents starting or running.

    `core` is the core the agent holds, None once it is recent.
    """

    agent_id: str
    core: int | None
    status: AgentStatus
    running_count: int
