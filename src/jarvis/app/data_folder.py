import json
from pathlib import Path

from jarvis.config import JarvisConfig

OWNER_PLUGIN_NAME = "owner"


class DataFolder:
    """The folders that `jarvis init` looks after.

    `folders` lists the data folder, `backups/` and `memory/` inside it, and the `skills` folder of
    the owner's plugin root (default `data/plugin`). `create` also writes the manifest
    `.claude-plugin/plugin.json` named `owner` into a default plugin root that lacks one; a plugin
    root the owner set keeps its own files. `pending` names every step `jarvis init` still has to
    do.
    """

    def __init__(self, config: JarvisConfig) -> None:
        self._data_dir = config.paths.data_dir
        self._plugin = config.owner_plugin_dir
        self._default_plugin = config.skills.owner_plugin_dir is None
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
                json.dumps({"name": OWNER_PLUGIN_NAME, "description": "The owner's skills"}) + "\n",
                encoding="utf-8",
            )
            created.append(manifest)
        return created

    def _manifest(self) -> Path:
        return self._plugin / ".claude-plugin" / "plugin.json"

    def _manifest_pending(self) -> bool:
        return self._default_plugin and not self._manifest().is_file()

    def pending(self) -> list[str]:
        """Returns the names of the init steps that still have something to do."""
        steps = {
            "folders": any(not folder.is_dir() for folder in self.folders())
            or self._manifest_pending(),
        }
        return [name for name, due in steps.items() if due]
