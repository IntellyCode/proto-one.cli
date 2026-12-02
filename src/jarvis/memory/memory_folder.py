import json
import os
import re
from pathlib import Path

from loguru import logger

from jarvis.memory.skills_history import SkillsHistory

MEMORY = "MEMORY.md"
OWNED = "skills.json"
PROBLEMS = "problems.md"
SKILL = re.compile(r"^skills/([a-z0-9]+(?:-[a-z0-9]+)*)/SKILL\.md$")
FACTS = "## Facts"
PREFERENCES = "## Standing preferences"
RECENT = "## Recent"
MISTAKES = "## Mistakes"
LEGACY_MISTAKES = "## Corrections waiting for a skill"
PROPOSED = "## Proposed rules"
HEADINGS = (FACTS, PREFERENCES, RECENT, MISTAKES)


class MemoryFolder:
    """The owner's memory file and the skills the memory pass keeps.

    `root` holds `MEMORY.md`, at most `max_chars` characters, with the sections `## Facts`,
    `## Standing preferences`, `## Recent`, `## Mistakes` and an optional
    `## Proposed rules`, in that order, and `skills.json`, the slugs of the skills the pass
    created. `skills_dir` is the shared Claude Code skills folder: skill `<slug>` is
    `<skills_dir>/<slug>/SKILL.md`, addressed as `skills/<slug>/SKILL.md`, with a kebab-case
    slug and front matter that opens with `name: <slug>`. `write` creates new skills, edits the
    skills the pass owns, and edits any other existing skill only when its slug is instructed.
    Every write replaces its file atomically, and each skill write joins the skills folder's git
    history through `SkillsHistory`.
    """

    def __init__(self, root: Path, skills_dir: Path, max_chars: int):
        self.root = root
        self.skills_dir = skills_dir
        self.max_chars = max_chars
        self._history = SkillsHistory(skills_dir)

    def memory(self) -> str:
        """Returns the text of `MEMORY.md`, empty while the file is absent.

        The heading `## Corrections waiting for a skill` of an older file reads as `## Mistakes`.
        """
        return _text(self.root / MEMORY).replace(f"\n{LEGACY_MISTAKES}\n", f"\n{MISTAKES}\n")

    def excess(self, text: str) -> str | None:
        """Returns how `text` exceeds the memory file's caps, or None when it is within them."""
        return _excess(text, self.max_chars)

    def owned(self) -> list[str]:
        """Returns the slugs of the skills the pass created, in creation order."""
        path = self.root / OWNED
        return json.loads(path.read_text()) if path.is_file() else []

    def slugs(self) -> list[str]:
        """Returns the slug of every skill in the skills folder, in name order."""
        return sorted(path.parent.name for path in self.skills_dir.glob("*/SKILL.md"))

    def skill(self, slug: str) -> str:
        """Returns the text of skill `slug`, empty while the skill is absent."""
        return _text(self.skills_dir / slug / "SKILL.md")

    def append_problems(self, text: str):
        """Appends `text` to the end of `problems.md`, which holds the wishes and defects found."""
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / PROBLEMS).open("a") as file:
            file.write(text if text.endswith("\n") else text + "\n")

    def record_owner_edits(self):
        """Commits the owner's uncommitted changes in the skills folder as `Owner edits`."""
        self._history.commit_owner_edits()

    def write(
        self, files: dict[str, str], instructed: set[str], summaries: dict[str, str] | None = None
    ) -> list[str]:
        """Replaces each file of `files`, keyed by its path, with its text.

        A new skill joins the owned skills. An existing skill outside the owned skills and
        outside `instructed` stays as it is.

        Args:
            files: The new text of each file, keyed by `MEMORY.md` or `skills/<slug>/SKILL.md`.
            instructed: The slugs of the skills the owner told Jarvis to change.
            summaries: The one-line commit message of each skill path; a skill without one is
                committed as `<slug>: update`.

        Returns:
            The paths of the refused skills.

        Raises:
            ValueError: A path is neither `MEMORY.md` nor a skill path, `MEMORY.md` exceeds
                `max_chars` or lacks its sections in order, or a skill's front matter misses
                its name; nothing is written.
        """
        for name, text in files.items():
            _check(name, text, self.max_chars)
        self.record_owner_edits()
        summaries = summaries or {}
        owned, existing = self.owned(), set(self.slugs())
        refused = []
        for name, text in files.items():
            if name == MEMORY:
                _replace(self.root / MEMORY, text)
                continue
            slug = SKILL.match(name)[1]
            if slug in existing and slug not in owned and slug not in instructed:
                logger.warning("Memory pass leaves skill {} as it is: it is the owner's", slug)
                refused.append(name)
                continue
            _replace(self.skills_dir / slug / "SKILL.md", text)
            self._history.commit_skill(slug, summaries.get(name) or f"{slug}: update")
            if slug not in existing and slug not in owned:
                owned.append(slug)
                _replace(self.root / OWNED, json.dumps(owned, indent=2) + "\n")
        return refused


def _text(path: Path) -> str:
    return path.read_text() if path.is_file() else ""


def _check(name: str, text: str, max_chars: int):
    if name == MEMORY:
        headings = [line for line in text.splitlines() if line.startswith("## ")]
        if [heading for heading in headings if heading != PROPOSED] != list(HEADINGS):
            raise ValueError(f"{MEMORY} lacks the sections {', '.join(HEADINGS)} in that order")
        if (excess := _excess(text, max_chars)) is not None:
            raise ValueError(f"{MEMORY} {excess}")
        return
    skill = SKILL.match(name)
    if skill is None:
        raise ValueError(f"{name!r} is outside the memory folder's files")
    if not text.startswith(f"---\nname: {skill[1]}\n"):
        raise ValueError(f"{name} opens without the front matter line 'name: {skill[1]}'")


def _excess(text: str, max_chars: int) -> str | None:
    if len(text) > max_chars:
        return f"holds {len(text)} characters, over {max_chars}"
    return None


def _replace(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text)
    os.replace(partial, path)
