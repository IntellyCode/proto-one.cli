from jarvis.contracts.events.event import Event
from jarvis.contracts.records.agent_entry import AgentEntry


class AgentOutput(Event):
    """One new entry of an agent's conversation."""

    agent_id: str
    entry: AgentEntry
