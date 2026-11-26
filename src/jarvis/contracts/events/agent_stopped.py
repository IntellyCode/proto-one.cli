from jarvis.contracts.events.event import Event


class AgentStopped(Event):
    """A restart of Jarvis stopped an agent that was working on `task`; `stopped_ts` dates it."""

    agent_id: str
    name: str
    task: str
    stopped_ts: float
