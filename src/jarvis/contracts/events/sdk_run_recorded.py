from jarvis.contracts.events.event import Event
from jarvis.contracts.records.sdk_run_record import SdkRunRecord


class SdkRunRecorded(Event):
    """A finished Claude SDK run."""

    record: SdkRunRecord
