from dataclasses import dataclass, replace

from jarvis.ui.entry import Entry


@dataclass(eq=False)
class Slot:
    """A place in the transcript that holds at most one entry, as a tool block or a line does."""

    entry: Entry | None = None

    def set(self, **changes: object) -> None:
        """Changes fields of the entry."""
        self.entry = replace(self.entry, **changes)

    def entries(self) -> list[Entry]:
        """Returns the entry, when the slot holds one."""
        return [] if self.entry is None else [self.entry]
