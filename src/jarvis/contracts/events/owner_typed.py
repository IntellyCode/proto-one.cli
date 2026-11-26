from jarvis.contracts.events.event import Event


class OwnerTyped(Event):
    """A key the owner pressed in any app, raised by the key tap; `paste` marks his Command-V."""

    paste: bool
