import datetime
from collections.abc import Callable
from pathlib import Path

from jarvis.atomic_write import atomic_write
from jarvis.notes.essay import FOLDERS, Essay, Folder
from jarvis.notes.essay_draft import EssayDraft
from jarvis.notes.thread_folder import SLUG

STAMP = "%Y-%m-%d-%H%M%S"


class Essays:
    """The essays Jarvis writes for the owner, one file each in `open/`, `ready/` or `closed/`.

    `root` is `<data_dir>/memory/interpretations`. An essay's name is kebab case. Every write first
    copies each file of the name, byte for byte, to `versions/<name>/<stamp>.md`, and leaves one
    file. Where the owner's editor has written a file back into another folder, the essay is the
    closed one, else the one written last.

    Args:
        root: The interpretations folder.
        now: The local time of a write, as `datetime.datetime.now`.
    """

    def __init__(self, root: Path, now: Callable[[], datetime.datetime]):
        self.root = root
        self._now = now

    def index(self) -> str:
        """Returns the session index of the essays.

        Open and ready essays come first under `## Essays: <how many>`, each as
        `### <name> (written <time>)`, its title, a blank line and its summary. Closed essays
        follow under `## Closed essays`, one line each with the title and the closing line.
        Returns an empty string while no essay exists.
        """
        essays = [Essay.read(self._files(name)[0]) for name in self.names()]
        live = sorted(
            (essay for essay in essays if not essay.closed), key=lambda essay: essay.folder
        )
        closed = [essay for essay in essays if essay.closed]
        sections = []
        if live:
            blocks = [
                f"### {essay.name} (written {essay.written:%Y-%m-%d %H:%M})\n"
                f"{essay.title}\n\n{essay.summary}".rstrip()
                for essay in live
            ]
            sections.append(f"## Essays: {len(live)}\n" + "\n\n".join(blocks))
        if closed:
            lines = [f"- {essay.name}: {essay.title} ({essay.closing_line})" for essay in closed]
            sections.append("## Closed essays\n" + "\n".join(lines))
        return "\n\n".join(sections)

    def names(self) -> list[str]:
        """Returns the name of every essay, once each, in order."""
        return sorted(
            {path.stem for folder in FOLDERS for path in (self.root / folder).glob("*.md")}
        )

    def find(self, name: str) -> Essay | None:
        """Returns essay `name`, or None while there is none or `name` is not kebab case."""
        if SLUG.match(name) is None or not (files := self._files(name)):
            return None
        return Essay.read(files[0])

    def draft(self, name: str) -> EssayDraft:
        """Returns a draft of essay `name`.

        Raises:
            ValueError: `name` is not kebab case.
        """
        if SLUG.match(name) is None:
            raise ValueError(f"{name!r} is not an essay name")
        return EssayDraft(self, self._now, name)

    def close(self, name: str, reason: str) -> str:
        """Moves essay `name` to `closed/` and appends the line `Closed <date>: <reason>`.

        Returns:
            The sentence that says it was closed.

        Raises:
            ValueError: There is no essay `name`, it is already closed, or `reason` is empty;
                nothing is written.
        """
        essay = self.find(name)
        if essay is None:
            raise ValueError(f"There is no essay named {name}; nothing closed.")
        if essay.closed:
            raise ValueError(f"The essay {name} is already closed.")
        if not reason.strip():
            raise ValueError("A closing needs a reason; nothing was closed.")
        self.write(name, "closed", essay.closed_text(self._now().date(), reason))
        return f"Closed the essay {name}; its file is kept."

    def write(self, name: str, folder: Folder, text: str, replacing: str | None = None):
        """Writes essay `name` into `folder` and leaves no file of it in another folder.

        Each file of the name is first copied to `versions/<name>/`, unless its text is
        `replacing`, the text the writer itself wrote last.
        """
        target = self.root / folder / f"{name}.md"
        files = self._files(name)
        own = None if replacing is None else replacing.encode()
        for path in files:
            if path.read_bytes() != own:
                self._keep(name, path)
        atomic_write(target, text)
        for path in files:
            if path != target:
                path.unlink()

    def _files(self, name: str) -> list[Path]:
        """Returns the files of essay `name`, the essay's own first."""
        files = [
            path for folder in FOLDERS if (path := self.root / folder / f"{name}.md").is_file()
        ]
        return sorted(files, key=lambda path: (path.parent.name != "closed", -path.stat().st_mtime))

    def _keep(self, name: str, path: Path):
        """Copies `path`, byte for byte, to a version of essay `name` at the time it is now."""
        folder = self.root / "versions" / name
        stamp = self._now().strftime(STAMP)
        kept, counter = folder / f"{stamp}.md", 2
        while kept.exists():
            kept, counter = folder / f"{stamp}-{counter}.md", counter + 1
        atomic_write(kept, path.read_bytes())
