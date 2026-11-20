import shutil
from pathlib import Path

from loguru import logger

from jarvis.skills.learned_skill_store import LearnedSkillStore
from jarvis.skills.skill_file import front_matter, skill_text
from jarvis.skills.worker_type import SLUG

OLD_RETIRED = ".retired"
MARKER = ".migrated"


class SkillMigration:
    """Copies the old worker type folders of `source` into the learned skill store once.

    An old worker type folder becomes the skill `skills/<slug>` and a retired one
    `retired/<slug>`, with its reason file, history and every front matter key; the key `when`
    becomes `description`. A slug that names an owner skill in `owner_names` stays with the owner.
    A folder that already exists in the store stays as it is. `source` keeps its files, and the
    marker file `.migrated` in the store root records the finished copy.
    """

    def __init__(self, source: Path, store: LearnedSkillStore, owner_names: set[str]):
        self._source = source
        self._store = store
        self._owner_names = owner_names

    def run(self):
        """Copies the old worker types when the marker file is absent, then writes the marker."""
        marker = self._store.root / MARKER
        if marker.exists():
            return
        active = self._folders(self._source)
        retired = self._folders(self._source / OLD_RETIRED)
        self._store.ensure_plugin()
        for folder in active:
            self._copy(folder, self._store.active / folder.name)
        for folder in retired:
            if self._copy(folder, self._store.retired / folder.name):
                reason = self._source / OLD_RETIRED / f"{folder.name}.reason"
                if reason.is_file():
                    shutil.copyfile(reason, self._store.retired / f"{folder.name}.reason")
        marker.write_text("")

    def _folders(self, root: Path) -> list[Path]:
        """Returns the slug-named subfolders of `root`, sorted."""
        if not root.is_dir():
            return []
        return [
            folder
            for folder in sorted(root.iterdir())
            if folder.is_dir() and SLUG.fullmatch(folder.name)
        ]

    def _copy(self, folder: Path, target: Path) -> bool:
        """Copies `folder` to `target`, renames its front matter key `when`, returns the copy.

        The result is true when the copy happened.
        """
        if folder.name in self._owner_names:
            logger.info("Skill {} stays with the owner's skill of that name", folder.name)
            return False
        if target.exists() or self._store.exists(folder.name):
            logger.info("Skill {} exists in the store and keeps its files", folder.name)
            return False
        shutil.copytree(folder, target)
        path = target / "SKILL.md"
        try:
            front, body = front_matter(path.read_text())
        except (OSError, ValueError) as error:
            logger.warning("Skill {} keeps its front matter as written: {}", folder.name, error)
            return True
        if "when" in front:
            renamed = {("description" if key == "when" else key): v for key, v in front.items()}
            path.write_text(skill_text(renamed, body))
        logger.info("Copied skill {} to {}", folder.name, target)
        return True
