from jarvis.contracts.events.event import Event


class AgentFinished(Event):
    """An agent's query ended with its final text, the report."""

    agent_id: str
    name: str
    report: str
