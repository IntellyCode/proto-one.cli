import os
import shutil
from pathlib import Path

from loguru import logger

from jarvis.worker_types.skill_file import front_matter, read_skill, skill_text
from jarvis.worker_types.worker_type import SLUG, WorkerType

CUT = "[The rest of this skill text stays in its SKILL.md file.]"
RETIRED = ".retired"


class WorkerTypeStore:
    """The worker type folders under `root`, active and retired.

    Each type is one `<slug>/SKILL.md`, active at the root and retired under `.retired` with the
    owner's reason in `<slug>.reason`. Every read scans the folders again, so a hand edit reaches
    the next read. A read for a session cuts a skill text at `max_chars` characters and adds the
    line `CUT`. Writes replace a file in one atomic step with mode 0o600, and a revision first
    copies the current file to `history/v<version>.md`. Retire and restore move the folder
    between the two places with `os.rename`.
    """

    def __init__(self, root: Path, max_chars: int):
        self.root = root
        self.max_chars = max_chars

    def scan(self) -> tuple[list[WorkerType], list[tuple[str, str]]]:
        """Returns the readable types, latest revision first, and the unreadable folders.

        Each unreadable entry pairs the folder name with the first line of its error. An active
        type reads with an empty `retired`; a retired one reads with its reason file's text, or
        `retired by the owner` when that file is gone. A skill text past `max_chars` characters
        reads as its first `max_chars` characters and the line `CUT`.
        """
        kinds: list[WorkerType] = []
        unreadable: list[tuple[str, str]] = []
        for root, active in ((self.root, True), (self.root / RETIRED, False)):
            if not root.is_dir():
                continue
            for folder in sorted(root.iterdir()):
                if not folder.is_dir() or not SLUG.fullmatch(folder.name):
                    continue
                try:
                    kind = read_skill(folder / "SKILL.md")
                except (OSError, ValueError) as error:
                    unreadable.append((folder.name, str(error).splitlines()[0]))
                    continue
                reason = self.root / RETIRED / f"{folder.name}.reason"
                if active:
                    retired = ""
                elif reason.exists():
                    retired = reason.read_text()
                else:
                    retired = "retired by the owner"
                kind = kind.model_copy(update={"retired": retired})
                if len(kind.skill) > self.max_chars:
                    kind = kind.model_copy(
                        update={"skill": kind.skill[: self.max_chars].rstrip() + "\n\n" + CUT}
                    )
                kinds.append(kind)
        kinds.sort(key=lambda kind: (-kind.updated_ts, kind.slug))
        return kinds, unreadable

    def all(self) -> list[WorkerType]:
        """Returns every readable type, active and retired, latest revision first."""
        return self.scan()[0]

    def get(self, slug: str) -> WorkerType | None:
        """Returns the type `slug` from either place, or None when its folder is missing."""
        return next((kind for kind in self.all() if kind.slug == slug), None)

    def exists(self, slug: str) -> bool:
        """Returns whether a folder named `slug` stands under either place."""
        return bool(SLUG.fullmatch(slug)) and (
            (self.root / slug).is_dir() or (self.root / RETIRED / slug).is_dir()
        )

    def create(
        self,
        slug: str,
        name: str,
        when: str,
        skill: str,
        tasks: list[str],
        now: float,
    ) -> WorkerType | None:
        """Writes a new type at version 1 in a folder it makes, and returns it.

        Returns None when the folder `slug` exists, and leaves that folder as it is.
        """
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = self.root / slug
        try:
            folder.mkdir(mode=0o700)
        except FileExistsError:
            logger.info("Worker type folder {} exists; the store keeps it as it is", slug)
            return None
        self._put(
            folder / "SKILL.md",
            skill_text(
                {"name": name, "when": when, "version": 1, "updated_ts": now, "tasks": tasks},
                skill,
            ),
        )
        logger.info("Worker type {} created", slug)
        return read_skill(folder / "SKILL.md")

    def revise(self, slug: str, when: str, skill: str, now: float) -> WorkerType | None:
        """Copies the current file to `history` and writes version + 1 with `when` and `skill`.

        Returns None when `root/<slug>/SKILL.md` fails to read. Every other front matter key
        stays as the owner wrote it; `description` carries `when` when the front matter holds
        `description` and no `when`.
        """
        folder = self.root / slug
        path = folder / "SKILL.md"
        try:
            current = read_skill(path)
        except (OSError, ValueError):
            return None
        history = folder / "history"
        history.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(path, history / f"v{current.version}.md")
        front, _ = front_matter(path.read_text())
        key = "description" if "description" in front and "when" not in front else "when"
        front[key] = when
        front["version"] = current.version + 1
        front["updated_ts"] = now
        self._put(path, skill_text(front, skill))
        logger.info("Worker type {} revised to version {}", slug, current.version + 1)
        return read_skill(path)

    def retire(self, slug: str, reason: str) -> bool:
        """Moves the folder `slug` under `.retired` and writes `reason` to its reason file.

        Returns False for a name that fails the slug pattern, a missing folder, and a name that
        already stands under `.retired`.
        """
        folder = self.root / slug
        retired = self.root / RETIRED / slug
        if not SLUG.fullmatch(slug) or not folder.is_dir() or retired.exists():
            return False
        (self.root / RETIRED).mkdir(mode=0o700, exist_ok=True)
        self._put(self.root / RETIRED / f"{slug}.reason", reason)
        os.rename(folder, retired)
        logger.info("Worker type {} retired: {}", slug, reason)
        return True

    def restore(self, slug: str) -> bool:
        """Moves the folder `slug` back from `.retired` and deletes its reason file.

        Returns False for a name that fails the slug pattern, a missing retired folder, and a
        name that already stands at the root.
        """
        folder = self.root / slug
        retired = self.root / RETIRED / slug
        if not SLUG.fullmatch(slug) or not retired.is_dir() or folder.exists():
            return False
        os.rename(retired, folder)
        (self.root / RETIRED / f"{slug}.reason").unlink(missing_ok=True)
        logger.info("Worker type {} restored", slug)
        return True

    def _put(self, path: Path, text: str):
        """Writes `text` to `path` through a temporary file and one atomic replace."""
        temporary = path.with_name(path.name + ".tmp")
        descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(text)
        os.replace(temporary, path)
