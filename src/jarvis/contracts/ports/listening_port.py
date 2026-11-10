from typing import Protocol

from jarvis.contracts.literals import ListenReason


class ListeningPort(Protocol):
    """The listening gate as seen by the brain and the interface."""

    @property
    def muted(self) -> bool:
        """Returns whether the gate is closed."""
        ...

    @property
    def woken_by_name(self) -> bool:
        """Returns whether the name opened the closed gate and no assistant turn has ended since."""
        ...

    def request_mute(self, reason: ListenReason) -> None:
        """Closes the gate at the assistant turn that ends the current reply."""
        ...

    def set_owner_muted(self, muted: bool) -> None:
        """Closes or opens the gate at the owner's key."""
        ...
