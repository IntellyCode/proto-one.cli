from jarvis.contracts.events.event import Event


class MuteToggleRequested(Event):
    """A request to toggle the owner's microphone mute, raised by a global key."""
