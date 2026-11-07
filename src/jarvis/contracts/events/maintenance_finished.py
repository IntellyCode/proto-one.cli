from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Role


class MaintenanceFinished(Event):
    """The end of a sleep-agent or lessons-consolidator pass."""

    role: Role
    job_id: str
    summary: str
    cost_usd: float | None
