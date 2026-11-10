from jarvis.contracts.events.event import Event
from jarvis.contracts.records.system_status import SystemStatus


class SystemStatusChanged(Event):
    """A system entering a startup or shutdown phase."""

    status: SystemStatus
