import datetime
from collections.abc import Callable

from jarvis.atomic_write import atomic_write
from jarvis.notes.essay_changes import word_changes
from jarvis.notes.essay_folder import STAMP, EssayFolder
from jarvis.notes.outcome import Outcome


class EssayDraft:
    """A write session on essay `name`, which saves and edits it against the owner's changes.

    The draft holds the live file as it stood when the draft began, and the text it last saw.
    `save` refuses once when the live file differs from that text and names the owner's changes;
    the next save keeps the owner's text as a version and replaces the essay. `edit` changes the
    live file and the version of this run.

    Args:
        folder: The essay files.
        now: The local time of a write.
        name: The kebab-case name of the essay.
    """

    def __init__(self, folder: EssayFolder, now: Callable[[], datetime.datetime], name: str):
        self.name = name
        self._folder = folder
        self._now = now
        self._seen = folder.live_text(name)
        self._version = None

    def save(self, title: str, summary: str, waits_for_owner: bool, essay: str) -> Outcome:
        """Writes the essay and a new version, or refuses once when the owner changed the essay.

        The essay goes to `open/` when `waits_for_owner` is true and to `ready/` otherwise, and it
        leaves any other folder it was in. Its text is the title line, `## Summary` and `## Essay`.
        Returns an Outcome refused with the owner's changes while the live file differs from the
        text this draft last saw, and done otherwise.
        """
        live = self._folder.live_text(self.name)
        if live != self._seen:
            changes = (
                word_changes(EssayFolder.body(self._seen or ""), EssayFolder.body(live or ""))
                or "(whitespace only)"
            )
            self._seen = live
            return Outcome(
                done=False,
                sentence=(
                    f"The owner changed the essay {self.name} since this draft began, so nothing "
                    f"was saved. His changes are:\n{changes}\nSave again to replace the essay "
                    "with this draft."
                ),
            )
        if not (title.strip() and summary.strip() and essay.strip()):
            return Outcome(
                done=False, sentence="An essay needs a title, a summary and text; nothing saved."
            )
        stamp = self._now().strftime(STAMP)
        text = f"{title.strip()}\n\n## Summary\n{summary.strip()}\n\n## Essay\n{essay.strip()}\n"
        folder = "open" if waits_for_owner else "ready"
        self._folder.keep_owner_text(self.name, stamp)
        self._folder.write(self.name, folder, text)
        self._version = self._folder.add_version(self.name, stamp, text)
        self._seen = text
        return Outcome(done=True, sentence=f"Saved the essay {self.name} in {folder}.")

    def edit(self, old: str, new: str) -> Outcome:
        """Replaces the one occurrence of `old` with `new` in the live essay and in the run version.

        Returns an Outcome refused with nothing changed when no save came before in this draft,
        when the essay is absent, or when `old` does not occur exactly once in both texts.
        """
        if self._version is None:
            return Outcome(
                done=False,
                sentence=f"The essay {self.name} is not saved yet; save it before you edit it.",
            )
        located = self._folder.locate(self.name)
        if located is None:
            return Outcome(done=False, sentence=f"The essay {self.name} is absent; nothing edited.")
        folder, path = located
        live = path.read_text(encoding="utf-8")
        version = self._version.read_text(encoding="utf-8")
        for where, text in (("the live essay", live), ("the saved version", version)):
            count = text.count(old)
            if count != 1:
                return Outcome(done=False, sentence=_count_sentence(count, where))
        edited = version.replace(old, new, 1)
        self._folder.write(self.name, folder, live.replace(old, new, 1))
        atomic_write(self._version, edited)
        self._seen = edited
        return Outcome(done=True, sentence=f"Edited the essay {self.name}.")


def _count_sentence(count: int, where: str) -> str:
    """Returns the refusal of an edit whose text occurs `count` times in `where`."""
    if count == 0:
        return (
            f"The text does not occur in {where}; nothing was edited. Quote it exactly as it reads."
        )
    return (
        f"The text occurs {count} times in {where}; nothing was edited. Quote a longer part of "
        "the essay so that it occurs once."
    )
