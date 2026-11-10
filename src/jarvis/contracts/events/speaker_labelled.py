from jarvis.contracts.events.event import Event
from jarvis.contracts.records.speaker_label import SpeakerLabel


class SpeakerLabelled(Event):
    """The speaker of one speech segment of a user utterance."""

    utterance_id: str
    label: SpeakerLabel
