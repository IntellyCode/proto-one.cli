from typing import Protocol

from jarvis.contracts.records.thought import Thought


class ThoughtPort(Protocol):
    """System 1's read side of the thoughts System 2 has passed."""

    def take(self, conversation_id: str) -> list[Thought]:
        """Removes the queued thoughts of the conversation and returns them, oldest first.

        Publishes nothing.
        """
        ...

    def put_back(self, thoughts: list[Thought]) -> None:
        """Returns `thoughts` to the front of the queue, oldest first.

        A `second` thought among them is published again as `ThoughtPassed`.
        """
        ...

    def take_second(self, thought_id: str) -> Thought | None:
        """Returns the queued `second` thought `thought_id`, or None when it has left the queue."""
        ...
