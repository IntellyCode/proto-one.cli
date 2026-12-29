import datetime
from collections.abc import Callable
from pathlib import Path

from jarvis.notes.essay import Essay
from jarvis.notes.essay_draft import EssayDraft
from jarvis.notes.essay_folder import STAMP, EssayFolder
from jarvis.notes.outcome import Outcome
from jarvis.notes.thread_folder import SLUG


class Essays:
    """The essays Jarvis writes for the owner, one file each in `open/`, `ready/` or `closed/`.

    `root` is `<data_dir>/memory/interpretations`. An essay's name is kebab case and unique across
    the three folders. The files, their copies and their versions are `EssayFolder`'s; this class
    answers the session with them.

    Args:
        root: The interpretations folder.
        now: The local time of a write, as `datetime.datetime.now`.
    """

    def __init__(self, root: Path, now: Callable[[], datetime.datetime]):
        self.root = root
        self._folder = EssayFolder(root)
        self._now = now

    def index(self) -> str:
        """Returns the session index of the essays.

        Open and ready essays come first, each as `### <name> (written <time>)`, its title, a blank
        line and its summary. Closed essays follow under `## Closed essays`, one line each with
        the title and the closing line. An essay the owner wrote into says so beside its name.
        Returns an empty string while no essay exists.
        """
        essays = [self._folder.essay(name) for name in self._folder.names()]
        live = sorted(
            (essay for essay in essays if essay.folder != "closed"),
            key=lambda essay: essay.folder,
        )
        closed = [essay for essay in essays if essay.folder == "closed"]
        sections = []
        if live:
            blocks = [
                f"### {essay.name} (written {essay.written:%Y-%m-%d %H:%M}"
                f"{', written into by hand since' if essay.written_into else ''})\n"
                f"{essay.title}\n\n{essay.summary}".rstrip()
                for essay in live
            ]
            sections.append("## Essays\n" + "\n\n".join(blocks))
        if closed:
            lines = [
                f"- {essay.name}: {essay.title} ({EssayFolder.closing_line(essay.text)})"
                f"{' written into by hand since' if essay.written_into else ''}"
                for essay in closed
            ]
            sections.append("## Closed essays\n" + "\n".join(lines))
        return "\n\n".join(sections)

    def names(self) -> list[str]:
        """Returns the name of every essay, in order."""
        return self._folder.names()

    def find(self, name: str) -> Essay | None:
        """Returns essay `name` with its folder, text, time written and the owner's changes.

        Returns None while there is no essay `name` or `name` is not kebab case.
        """
        if SLUG.match(name) is None or (essay := self._folder.essay(name)) is None:
            return None
        return essay.model_copy(update={"his_changes": self._folder.his_changes(name)})

    def written_since(self, ts: float) -> bool:
        """Returns whether the owner's words in some essay were saved at `ts` or later.

        `ts` is in epoch seconds.
        """
        return any(
            path.stat().st_mtime >= ts
            for name in self._folder.names()
            for path in self._folder.written_into(name)
        )

    def draft(self, name: str) -> EssayDraft:
        """Returns a draft of essay `name`, which holds the live file as it stands now.

        Raises:
            ValueError: `name` is not kebab case.
        """
        if SLUG.match(name) is None:
            raise ValueError(f"{name!r} is not an essay name")
        return EssayDraft(self._folder, self._now, name)

    def close(self, name: str, reason: str) -> Outcome:
        """Moves essay `name` to `closed/` and appends the line `Closed <date>: <reason>`.

        The file is kept, and the owner's text it holds is kept as a version when it differs from
        the latest one. Returns an Outcome refused with nothing written while there is no essay
        `name`, the essay is already closed, or `reason` is empty.
        """
        copies = self._folder.copies(name) if SLUG.match(name) else []
        if not copies:
            return Outcome(done=False, sentence=f"There is no essay named {name}; nothing closed.")
        folder, _ = copies[0]
        if folder == "closed":
            return Outcome(done=False, sentence=f"The essay {name} is already closed.")
        if not reason.strip():
            return Outcome(done=False, sentence="A closing needs a reason; nothing was closed.")
        now = self._now()
        text = EssayFolder.closed_text(self._folder.texts(name)[folder], now.date(), reason)
        self._folder.write(name, "closed", text, now.strftime(STAMP))
        return Outcome(done=True, sentence=f"Closed the essay {name}; its file is kept.")
