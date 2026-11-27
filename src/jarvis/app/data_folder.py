import datetime
import json
import shutil
import sqlite3
from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.memory.memory_folder import MEMORY

DATABASE = "jarvis.db"
BACKUP_PREFIX = "pre-lean-"
OWNER_PERSON = "owner"
OWNER_PLUGIN_NAME = "owner"


class DataFolder:
    """The folders, the earlier database and the memory file that `jarvis init` looks after.

    `folders` lists the data folder, `backups/` and `memory/` inside it, and the `skills` folder of
    the owner's plugin root (default `data/plugin`). `create` also writes the manifest
    `.claude-plugin/plugin.json` named `owner` into a default plugin root that lacks one; a plugin
    root the owner set keeps its own files. An earlier Jarvis left a database `jarvis.db` in the
    data folder. `backup` copies that database through the sqlite backup API and the `memory/`
    folder into `backups/pre-lean-<YYYYMMDD-HHMMSS>/`, once: `backup_pending` holds while a database
    exists and no `pre-lean-*` folder does. The memory file `memory/MEMORY.md` is
    absent while the file is missing or empty; `seed_pending` holds for an earlier database and an
    absent memory file. `pending` names every step `jarvis init` still has to do.
    """

    def __init__(self, config: JarvisConfig) -> None:
        self._data_dir = config.paths.data_dir
        self._plugin = config.owner_plugin_dir
        self._default_plugin = config.skills.owner_plugin_dir is None
        self._database = self._data_dir / DATABASE
        self._backups = self._data_dir / "backups"

    def folders(self) -> list[Path]:
        """Returns the folders Jarvis needs before it writes."""
        return [self._data_dir, self._backups, self._data_dir / "memory", self._plugin / "skills"]

    def create(self) -> list[Path]:
        """Creates the missing folders and manifest and returns the paths it created."""
        created = [folder for folder in self.folders() if not folder.is_dir()]
        for folder in created:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self._manifest_pending():
            manifest = self._manifest()
            manifest.parent.mkdir(mode=0o700, exist_ok=True)
            manifest.write_text(
                json.dumps({"name": OWNER_PLUGIN_NAME, "description": "The owner's skills"}) + "\n"
            )
            created.append(manifest)
        return created

    def _manifest(self) -> Path:
        return self._plugin / ".claude-plugin" / "plugin.json"

    def _manifest_pending(self) -> bool:
        return self._default_plugin and not self._manifest().is_file()

    def has_database(self) -> bool:
        """Returns whether an earlier Jarvis left its database in the data folder."""
        return self._database.is_file()

    def backup_pending(self) -> bool:
        """Returns whether a database exists and no pre-lean backup exists."""
        return self.has_database() and not self.backups()

    def backups(self) -> list[Path]:
        """Returns the pre-lean backup folders, oldest first."""
        return sorted(self._backups.glob(f"{BACKUP_PREFIX}*")) if self._backups.is_dir() else []

    def backup(self) -> Path:
        """Copies the database and the memory files into a new pre-lean folder and returns it.

        The copy builds in a `.partial` folder that takes its name when complete.
        """
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self._backups / f"{BACKUP_PREFIX}{stamp}"
        partial = self._backups / f".{target.name}.partial"
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        source = sqlite3.connect(f"file:{self._database}?mode=ro", uri=True)
        copy = sqlite3.connect(partial / DATABASE)
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        memory = self._data_dir / "memory"
        if memory.is_dir():
            shutil.copytree(memory, partial / "memory")
        partial.rename(target)
        return target

    def owner_name(self) -> str | None:
        """Returns the owner's name stored in the earlier database, None while it holds none."""
        with sqlite3.connect(f"file:{self._database}?mode=ro", uri=True) as connection:
            row = connection.execute(
                "SELECT name FROM persons WHERE person_id = ?", (OWNER_PERSON,)
            ).fetchone()
        return row[0] if row else None

    def seed_pending(self) -> bool:
        """Returns whether a database exists and the memory file is absent."""
        memory = self._data_dir / "memory" / MEMORY
        return self.has_database() and not (memory.is_file() and memory.read_text())

    def pending(self) -> list[str]:
        """Returns the names of the init steps that still have something to do."""
        steps = {
            "folders": any(not folder.is_dir() for folder in self.folders())
            or self._manifest_pending(),
            "backup": self.backup_pending(),
            "memory seed": self.seed_pending(),
        }
        return [name for name, due in steps.items() if due]
