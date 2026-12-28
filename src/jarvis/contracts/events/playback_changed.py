from jarvis.contracts.events.event import Event


class PlaybackChanged(Event):
    """An edge of playback: samples first reach the device, or the queue drains.

    `utterance_id` is the reply whose samples play, `None` when none applies. `typed` marks a
    reply written as text.
    """

    playing: bool
    utterance_id: str | None
    typed: bool = False
