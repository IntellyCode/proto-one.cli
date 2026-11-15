from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Role


class MaintenanceFinished(Event):
    """The end of a sleep-agent, lessons-consolidator or skill pass."""

    role: Role
    job_id: str
    summary: str
    cost_usd: float | None
