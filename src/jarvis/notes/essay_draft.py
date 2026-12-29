import datetime
from collections.abc import Callable
from typing import TYPE_CHECKING

from jarvis.notes.essay import Essay, Folder, compose

if TYPE_CHECKING:
    from jarvis.notes.essays import Essays


class EssayDraft:
    """A write session on essay `name`, which saves and edits it.

    An essay closed after the draft was made, or after its last save, stays closed: the draft
    writes nothing more, and `closed_meanwhile` turns true.

    Args:
        essays: The essays.
        now: The local time of a write.
        name: The kebab-case name of the essay.
    """

    def __init__(self, essays: "Essays", now: Callable[[], datetime.datetime], name: str):
        self.name = name
        self._essays = essays
        self._now = now
        found = essays.find(name)
        self._was_closed = found is not None and found.closed
        self._written: str | None = None
        self.closed_meanwhile = False

    def save(self, title: str, summary: str, waits_for_owner: bool, essay: str) -> str:
        """Writes the essay whole, into `open/` when it waits for the owner and `ready/` otherwise.

        Returns:
            The sentence that says where it was saved.

        Raises:
            ValueError: The owner closed the essay, or a part is empty; nothing is written.
        """
        self._current()
        if not (title.strip() and summary.strip() and essay.strip()):
            raise ValueError("An essay needs a title, a summary and text; nothing saved.")
        folder = "open" if waits_for_owner else "ready"
        self._write(folder, compose(title, summary, essay, self._now()))
        self._was_closed = False
        return f"Saved the essay {self.name} in {folder}."

    def edit(self, old: str, new: str) -> str:
        """Replaces the one occurrence of `old` in the essay with `new`.

        Returns:
            The sentence that says it was edited.

        Raises:
            ValueError: No save came before in this draft, the essay is absent or closed, or
                `old` does not occur exactly once; nothing is written.
        """
        if self._written is None:
            raise ValueError(f"The essay {self.name} is not saved yet; save it before you edit it.")
        current = self._current()
        if current is None:
            raise ValueError(f"The essay {self.name} is absent; nothing edited.")
        count = current.text.count(old)
        if count == 0:
            raise ValueError(
                "The text does not occur in the essay; nothing was edited. Quote it exactly as "
                "it reads."
            )
        if count > 1:
            raise ValueError(
                f"The text occurs {count} times in the essay; nothing was edited. Quote a longer "
                "part of the essay so that it occurs once."
            )
        self._write(current.folder, current.text.replace(old, new, 1))
        return f"Edited the essay {self.name}."

    def _write(self, folder: Folder, text: str):
        self._essays.write(self.name, folder, text, replacing=self._written)
        self._written = text

    def _current(self) -> Essay | None:
        """Returns the essay as it stands, and refuses one closed since the draft last saw it."""
        found = self._essays.find(self.name)
        if found is None or not found.closed or self._was_closed:
            return found
        self.closed_meanwhile = True
        raise ValueError(
            f"The owner closed the essay {self.name} while you were writing it: "
            f"{found.closing_line}. His decision stands, so nothing was saved and this subject is "
            "finished. End here."
        )
