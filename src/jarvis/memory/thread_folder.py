import datetime
import os
import re
from pathlib import Path
from typing import Literal

from loguru import logger
from pydantic import BaseModel

from jarvis.memory.memory_edits import MemoryEdits

THREADS = "threads/"
FOLDERS = ("open", "closed")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ADDRESS = re.compile(r"^threads/(open|closed)/([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
SUMMARY = "Summary"
OPEN_QUESTIONS = "Open questions"
WHERE = "Where it stands"


class Thread(BaseModel):
    """One thread of the memory folder: a subject the owner discussed, with its folder and text.

    `changed` is the local date its file last changed. `subheading`, `summary` and `section`
    read the parts of `text`.
    """

    slug: str
    folder: Literal["open", "closed"]
    text: str
    changed: datetime.date

    @property
    def subheading(self) -> str:
        """Returns the first line of the text, stripped."""
        return self.text.split("\n", 1)[0].strip()

    @property
    def summary(self) -> str:
        """Returns the body of the `## Summary` section, or an empty string when it is absent."""
        return self.section(SUMMARY) or ""

    def section(self, heading: str) -> str | None:
        """Returns the body of the `## <heading>` section, stripped, or None when it is absent.

        The body runs to the next `## ` heading line or the end of the text. Only heading lines
        match, so a `## <heading>` inside another section's text is not a section.
        """
        return _section(self.text, heading)


class ThreadFolder:
    """The threads of the memory folder, one file each under `open/` or `closed/`.

    `root` is `<data_dir>/memory/threads`. A thread is `<root>/<folder>/<slug>.md`, its slug in
    kebab case and unique across both folders. A valid thread's first line is its subheading and
    its `## Summary` section holds text (`valid`). `index` lists the open threads with their
    summaries and the closed ones with their subheadings. Every write replaces its file
    atomically.

    Args:
        root: The threads folder.
    """

    def __init__(self, root: Path):
        self.root = root

    def threads(self) -> list[Thread]:
        """Returns every thread, open threads first, each folder in slug order."""
        return [
            _thread(path, folder)
            for folder in FOLDERS
            for path in sorted((self.root / folder).glob("*.md"))
        ]

    def thread(self, slug: str) -> Thread | None:
        """Returns thread `slug` from whichever folder holds it.

        Returns None while the thread is absent or `slug` is not kebab case.
        """
        if SLUG.match(slug) is None:
            return None
        for folder in FOLDERS:
            path = self._path(folder, slug)
            if path.is_file():
                return _thread(path, folder)
        return None

    @staticmethod
    def check(text: str) -> str | None:
        """Returns why `text` is not a valid thread, in one sentence, or None when it is valid."""
        first = text.split("\n", 1)[0].strip()
        if not first:
            return "The thread's first line is empty; it must be a subheading."
        if first.startswith("#"):
            return "The thread's first line starts with #; it must be a plain subheading."
        if not _section(text, SUMMARY):
            return "The thread has no text under ## Summary."
        return None

    @staticmethod
    def valid(text: str) -> bool:
        """Returns whether `text` is a valid thread."""
        return ThreadFolder.check(text) is None

    def index(self) -> str:
        """Returns the session index of the threads.

        Open threads come first, each as `### <slug>`, its subheading, a blank line and its
        summary. Closed threads follow under `## Closed threads`, one line each as
        `- <slug>: <subheading>`. A group with no threads is left out.
        """
        threads = self.threads()
        opened = [thread for thread in threads if thread.folder == "open"]
        closed = [thread for thread in threads if thread.folder == "closed"]
        sections = []
        if opened:
            blocks = [
                f"### {thread.slug}\n{thread.subheading}\n\n{thread.summary}" for thread in opened
            ]
            sections.append("## Open threads\n" + "\n\n".join(blocks))
        if closed:
            lines = [f"- {thread.slug}: {thread.subheading}" for thread in closed]
            sections.append("## Closed threads\n" + "\n".join(lines))
        index = "\n\n".join(sections)
        logger.debug(
            "Thread index: open={} closed={} chars={}", len(opened), len(closed), len(index)
        )
        return index

    def review(self) -> list[str]:
        """Returns one line per open thread for the `# Review today` section.

        Each line is `- <slug> (last changed <date>): <open questions>`, the questions joined on
        one line, or `none` when the thread has no `## Open questions` section.
        """
        lines = []
        for thread in self.threads():
            if thread.folder != "open":
                continue
            questions = thread.section(OPEN_QUESTIONS)
            text = " ".join(questions.split()) if questions is not None else "none"
            lines.append(f"- {thread.slug} (last changed {thread.changed.isoformat()}): {text}")
        return lines

    def create(self, folder: str, slug: str, text: str) -> bool:
        """Writes a new thread `slug` with `text` into `folder`.

        Returns:
            True when the thread is written; False, with nothing written, when `slug` exists in
            either folder.

        Raises:
            ValueError: `folder` is not `open` or `closed`, `slug` is not kebab case, or `text`
                is not a valid thread.
        """
        self._check(folder, slug, text)
        if self.thread(slug) is not None:
            return False
        _replace(self._path(folder, slug), text)
        return True

    def replace(self, slug: str, folder: str, text: str):
        """Writes `text` as thread `slug` in `folder` and removes its copy from the other folder.

        Raises:
            ValueError: `folder` is not `open` or `closed`, `slug` is not kebab case, `text` is
                not a valid thread, or the thread is absent.
        """
        self._check(folder, slug, text)
        if self.thread(slug) is None:
            raise ValueError(f"Thread {slug} is absent; nothing to replace")
        other = next(name for name in FOLDERS if name != folder)
        _replace(self._path(folder, slug), text)
        self._path(other, slug).unlink(missing_ok=True)

    def apply(self, path: str, block: str) -> bool:
        """Writes one thread block of a reply and returns whether the thread was written.

        A block of plain text is the whole thread: it creates the thread, or replaces the thread
        of its slug in the block's folder. A block of operations (`MemoryEdits`) applies to the
        thread's current text, and the result replaces the thread in the block's folder. An
        absent thread, or a result that is not a valid thread, logs a warning and writes nothing.

        Raises:
            ValueError: `path` is not a thread path.
        """
        folder, slug = self.address(path)
        if not MemoryEdits.holds(block):
            reason = self.check(block)
            if reason is not None:
                logger.warning("Reflector skips thread {}: {}", path, reason)
                return False
            if not self.create(folder, slug, block):
                self.replace(slug, folder, block)
            return True
        current = self.thread(slug)
        if current is None:
            logger.warning("Reflector skips edits to thread {}: it is absent", slug)
            return False
        text = MemoryEdits.apply(current.text, block, path)
        reason = self.check(text)
        if reason is not None:
            logger.warning("Reflector skips thread {}: {}", path, reason)
            return False
        self.replace(slug, folder, text)
        return True

    def closing(self, slug: str, reason: str, today: datetime.date) -> str | None:
        """Returns the text open thread `slug` takes when closed, or None when it cannot close.

        The text is the thread with the line `Closed in review on <date>: <reason>` appended to
        its Where it stands section. None is returned while the thread is not open or has no
        Where it stands section.
        """
        thread = self.thread(slug)
        if thread is None or thread.folder != "open":
            return None
        line = f"Closed in review on {today.isoformat()}: {' '.join(reason.split())}"
        edit = f"--- append ## {WHERE}\n{line}"
        text = MemoryEdits.apply(thread.text, edit, f"threads/open/{slug}.md")
        return None if text == thread.text else text

    def close(self, slug: str, reason: str, today: datetime.date) -> bool:
        """Closes open thread `slug`, appends the reason to its Where it stands and moves it.

        Returns True when the thread moves to `closed/`. Returns False, with a warning and
        nothing written, when the thread is not open, has no Where it stands section, or the
        closed text is not a valid thread.
        """
        text = self.closing(slug, reason, today)
        if text is None:
            logger.warning(
                "Reflector skips closing thread {}: it is not open or has no Where it stands", slug
            )
            return False
        if (why := self.check(text)) is not None:
            logger.warning("Reflector skips closing thread {}: {}", slug, why)
            return False
        self.replace(slug, "closed", text)
        return True

    @staticmethod
    def address(path: str) -> tuple[str, str]:
        """Returns the folder and slug of the reply path `threads/<folder>/<slug>.md`.

        Raises:
            ValueError: `path` is not a thread path.
        """
        match = ADDRESS.match(path)
        if match is None:
            raise ValueError(f"{path!r} is not a thread path")
        return match[1], match[2]

    def _path(self, folder: str, slug: str) -> Path:
        return self.root / folder / f"{slug}.md"

    def _check(self, folder: str, slug: str, text: str):
        if folder not in FOLDERS:
            raise ValueError(f"{folder!r} is not a thread folder")
        if SLUG.match(slug) is None:
            raise ValueError(f"{slug!r} is not a thread slug")
        reason = self.check(text)
        if reason is not None:
            raise ValueError(reason)


def _section(text: str, heading: str) -> str | None:
    match = re.search(
        rf"^## {re.escape(heading)}[ \t]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    return match[1].strip() if match else None


def _thread(path: Path, folder: Literal["open", "closed"]) -> Thread:
    return Thread(
        slug=path.stem,
        folder=folder,
        text=path.read_text(),
        changed=datetime.date.fromtimestamp(path.stat().st_mtime),
    )


def _replace(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text)
    os.replace(partial, path)
