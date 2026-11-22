from typing import Literal

from jarvis.contracts.events.event import Event

QueueNoteKind = Literal["held_speech", "cut", "held_item", "task_started"]


class QueueNoted(Event):
    """One note on how the turn path treated speech or an item, for the screen.

    `kind` is `held_speech` for speech held for after the reply, `cut` for a reply cut,
    `held_item` for an item held because the owner started speaking, and `task_started` for a
    task started from a tool call held at a pause; `text` is the note's short wording.
    """

    kind: QueueNoteKind
    text: str
