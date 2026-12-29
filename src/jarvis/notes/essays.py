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
    the three folders. The files and their versions are `EssayFolder`'s; this class answers the
    session with them.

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
        the title and the closing line. Returns an empty string while no essay exists.
        """
        live = [
            self._folder.essay(folder, path)
            for folder in ("open", "ready")
            for path in self._folder.files(folder)
        ]
        closed = [self._folder.essay("closed", path) for path in self._folder.files("closed")]
        sections = []
        if live:
            blocks = [
                f"### {essay.name} (written {essay.written:%Y-%m-%d %H:%M})\n"
                f"{essay.title}\n\n{essay.summary}".rstrip()
                for essay in live
            ]
            sections.append("## Essays\n" + "\n\n".join(blocks))
        if closed:
            lines = [
                f"- {essay.name}: {essay.title} ({EssayFolder.closing_line(essay.text)})"
                for essay in closed
            ]
            sections.append("## Closed essays\n" + "\n".join(lines))
        return "\n\n".join(sections)

    def find(self, name: str) -> Essay | None:
        """Returns essay `name` with its folder, text, time written and the owner's changes.

        Returns None while there is no essay `name` or `name` is not kebab case.
        """
        located = self._folder.locate(name)
        if located is None:
            return None
        return self._folder.essay(*located)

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
        located = self._folder.locate(name)
        if located is None:
            return Outcome(done=False, sentence=f"There is no essay named {name}; nothing closed.")
        folder, path = located
        if folder == "closed":
            return Outcome(done=False, sentence=f"The essay {name} is already closed.")
        if not reason.strip():
            return Outcome(done=False, sentence="A closing needs a reason; nothing was closed.")
        now = self._now()
        self._folder.keep_owner_text(name, now.strftime(STAMP))
        text = EssayFolder.closed_text(path.read_text(encoding="utf-8"), now.date(), reason)
        self._folder.write(name, "closed", text)
        return Outcome(done=True, sentence=f"Closed the essay {name}; its file is kept.")
