import json
import os
import shutil
from pathlib import Path

from loguru import logger

from jarvis.skills.skill_file import front_matter, read_skill, skill_text
from jarvis.skills.worker_type import SLUG, WorkerType

PLUGIN = {
    "name": "jarvis-learned",
    "version": "1.0.0",
    "description": "Jarvis's learned skills.",
}


class LearnedSkillStore:
    """The learned skill folders under `root`, the plugin root `data/skills`, active and retired.

    Each skill is one `<slug>/SKILL.md`, active under `root/skills` and retired under
    `root/retired` with the owner's reason in `<slug>.reason`. `root/.claude-plugin/plugin.json`
    makes `root` a Claude Code plugin. Every read scans the folders again, so a hand edit reaches
    the next read. Writes replace a file in one atomic step with mode 0o600, and a revision first
    copies the current file to `history/v<version>.md`. Retire and restore move the folder
    between the two places with `os.rename`.
    """

    def __init__(self, root: Path):
        self.root = root
        self.active = root / "skills"
        self.retired = root / "retired"

    def ensure_plugin(self):
        """Writes `.claude-plugin/plugin.json` once; an existing file stays as it is."""
        manifest = self.root / ".claude-plugin" / "plugin.json"
        if manifest.exists():
            return
        manifest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._put(manifest, json.dumps(PLUGIN, indent=2) + "\n")

    def scan(self) -> tuple[list[WorkerType], list[tuple[str, str]]]:
        """Returns the readable types, latest revision first, and the unreadable folders.

        Each unreadable entry pairs the folder name with the first line of its error. An active
        type reads with an empty `retired`; a retired one reads with its reason file's text, or
        `retired by the owner` when that file is gone.
        """
        kinds: list[WorkerType] = []
        unreadable: list[tuple[str, str]] = []
        for root, active in ((self.active, True), (self.retired, False)):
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
                reason = self.retired / f"{folder.name}.reason"
                if active:
                    retired = ""
                elif reason.exists():
                    retired = reason.read_text()
                else:
                    retired = "retired by the owner"
                kind = kind.model_copy(update={"retired": retired})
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
            (self.active / slug).is_dir() or (self.retired / slug).is_dir()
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
        self.ensure_plugin()
        self.active.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = self.active / slug
        try:
            folder.mkdir(mode=0o700)
        except FileExistsError:
            logger.info("Learned skill folder {} exists; the store keeps it as it is", slug)
            return None
        self._put(
            folder / "SKILL.md",
            skill_text(
                {
                    "name": name,
                    "description": when,
                    "version": 1,
                    "updated_ts": now,
                    "tasks": tasks,
                },
                skill,
            ),
        )
        logger.info("Learned skill {} created", slug)
        return read_skill(folder / "SKILL.md")

    def revise(self, slug: str, when: str, skill: str, now: float) -> WorkerType | None:
        """Copies the current file to `history` and writes version + 1 with `when` and `skill`.

        Returns None when `<slug>/SKILL.md` fails to read. Every other front matter key stays as
        the owner wrote it, and `description` carries `when`.
        """
        folder = self.active / slug
        path = folder / "SKILL.md"
        try:
            current = read_skill(path)
        except (OSError, ValueError):
            return None
        history = folder / "history"
        history.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(path, history / f"v{current.version}.md")
        front, _ = front_matter(path.read_text())
        front.pop("when", None)
        front["description"] = when
        front["version"] = current.version + 1
        front["updated_ts"] = now
        self._put(path, skill_text(front, skill))
        logger.info("Learned skill {} revised to version {}", slug, current.version + 1)
        return read_skill(path)

    def retire(self, slug: str, reason: str) -> bool:
        """Moves the folder `slug` under `retired` and writes `reason` to its reason file.

        Returns False for a name that fails the slug pattern, a missing folder, and a name that
        already stands under `retired`.
        """
        folder = self.active / slug
        retired = self.retired / slug
        if not SLUG.fullmatch(slug) or not folder.is_dir() or retired.exists():
            return False
        self.retired.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._put(self.retired / f"{slug}.reason", reason)
        os.rename(folder, retired)
        logger.info("Learned skill {} retired: {}", slug, reason)
        return True

    def restore(self, slug: str) -> bool:
        """Moves the folder `slug` back from `retired` and deletes its reason file.

        Returns False for a name that fails the slug pattern, a missing retired folder, and a
        name that already stands under `skills`.
        """
        folder = self.active / slug
        retired = self.retired / slug
        if not SLUG.fullmatch(slug) or not retired.is_dir() or folder.exists():
            return False
        os.rename(retired, folder)
        (self.retired / f"{slug}.reason").unlink(missing_ok=True)
        logger.info("Learned skill {} restored", slug)
        return True

    def _put(self, path: Path, text: str):
        """Writes `text` to `path` through a temporary file and one atomic replace."""
        temporary = path.with_name(path.name + ".tmp")
        descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(text)
        os.replace(temporary, path)
