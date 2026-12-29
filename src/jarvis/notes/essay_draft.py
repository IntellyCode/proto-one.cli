import datetime
from collections.abc import Callable

from jarvis.atomic_write import atomic_write
from jarvis.notes.essay_changes import word_changes
from jarvis.notes.essay_folder import STAMP, EssayFolder, Folder
from jarvis.notes.outcome import Outcome


class EssayDraft:
    """A write session on essay `name`, which saves and edits it against the owner's changes.

    The draft holds the essay's files as it last saw them. `save` refuses once when they differ
    from that and names the owner's changes; the next save keeps the owner's text as a version and
    replaces the essay. `edit` changes the essay and the version of this run. An essay closed since
    the draft last saw it stays closed: the draft writes nothing more, and `closed_meanwhile` turns
    true.

    Args:
        folder: The essay files.
        now: The local time of a write.
        name: The kebab-case name of the essay.
    """

    def __init__(self, folder: EssayFolder, now: Callable[[], datetime.datetime], name: str):
        self.name = name
        self._folder = folder
        self._now = now
        self._seen = folder.texts(name)
        self._version = None
        self.closed_meanwhile = False

    def save(self, title: str, summary: str, waits_for_owner: bool, essay: str) -> Outcome:
        """Writes the essay and a new version, or refuses when the owner changed or closed it.

        The essay goes to `open/` when `waits_for_owner` is true and to `ready/` otherwise, and it
        leaves any other folder it was in. Its text is the title line, `## Summary` and `## Essay`.
        Returns an Outcome refused for good once the owner closed the essay, refused once with his
        changes while the files differ from those this draft last saw, and done otherwise.
        """
        texts = self._folder.texts(self.name)
        if (closed := self._closed(texts)) is not None:
            return closed
        if texts != self._seen:
            changes = self._changes(texts) or "(whitespace only)"
            self._seen = texts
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
        stamp = self._stamp()
        text = f"{title.strip()}\n\n## Summary\n{summary.strip()}\n\n## Essay\n{essay.strip()}\n"
        folder = "open" if waits_for_owner else "ready"
        self._folder.write(self.name, folder, text, stamp)
        self._version = self._folder.add_version(self.name, stamp, text)
        self._seen = {folder: text}
        return Outcome(done=True, sentence=f"Saved the essay {self.name} in {folder}.")

    def edit(self, old: str, new: str) -> Outcome:
        """Replaces the one occurrence of `old` with `new` in the live essay and in the run version.

        Returns an Outcome refused with nothing changed when no save came before in this draft,
        when the essay is absent or closed, or when `old` does not occur exactly once in both
        texts.
        """
        if self._version is None:
            return Outcome(
                done=False,
                sentence=f"The essay {self.name} is not saved yet; save it before you edit it.",
            )
        texts = self._folder.texts(self.name)
        if (closed := self._closed(texts)) is not None:
            return closed
        if not texts:
            return Outcome(done=False, sentence=f"The essay {self.name} is absent; nothing edited.")
        folder, live = next(iter(texts.items()))
        version = self._version.read_text(encoding="utf-8")
        for where, text in (("the live essay", live), ("the saved version", version)):
            count = text.count(old)
            if count != 1:
                return Outcome(done=False, sentence=_count_sentence(count, where))
        edited = version.replace(old, new, 1)
        self._folder.write(self.name, folder, live.replace(old, new, 1), self._stamp())
        atomic_write(self._version, edited)
        self._seen = {folder: edited}
        return Outcome(done=True, sentence=f"Edited the essay {self.name}.")

    def _stamp(self) -> str:
        return self._now().strftime(STAMP)

    def _closed(self, texts: dict[Folder, str]) -> Outcome | None:
        """Returns the refusal of a write to an essay closed since the draft last saw it."""
        if next(iter(texts), None) != "closed" or next(iter(self._seen), None) == "closed":
            return None
        self.closed_meanwhile = True
        return Outcome(
            done=False,
            sentence=(
                f"The owner closed the essay {self.name} while you were writing it: "
                f"{EssayFolder.closing_line(texts['closed'])}. His decision stands, so nothing was "
                "saved and this subject is finished. End here."
            ),
        )

    def _changes(self, texts: dict[Folder, str]) -> str:
        """Returns what the owner changed in `texts` since the draft last saw the essay."""
        seen = list(self._seen.values())
        new = {folder: text for folder, text in texts.items() if text not in seen}
        if not texts:
            new = {next(iter(self._seen)): ""}
        lines = []
        for folder, text in new.items():
            base = self._folder.base_of(self.name, text, self._seen.get(folder), seen)
            lines += word_changes(base, EssayFolder.body(text)).splitlines()
        return "\n".join(dict.fromkeys(lines))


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
