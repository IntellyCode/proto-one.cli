from jarvis.contracts.events.event import Event
from jarvis.contracts.records.heartbeat_record import HeartbeatRecord


class HeartbeatTicked(Event):
    """A finished heartbeat tick."""

    record: HeartbeatRecord
