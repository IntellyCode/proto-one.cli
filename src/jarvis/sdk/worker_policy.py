import json
import os
from pathlib import Path

from jarvis.config.access_config import AccessConfig
from jarvis.config.paths_config import PathsConfig


class WorkerPolicy:
    """Writes the settings file that holds one session's deny rules.

    `deny` is `access.deny_read` and a pattern pair (`<entry>` and `<entry>/**`, under the path
    and the real path of the data folder) for each entry directly inside the data folder other
    than `workspace`. Jarvis's data folder is closed except its workspace, and the entries are
    read when the list is asked for. The settings JSON holds
    `permissions.deny` with a `Read(...)` and an `Edit(...)` rule per deny pattern, rendered from
    `deny` at the call of `write`, and the rules `Bash(osascript:*)` and `Bash(shortcuts:*)`.
    Files are written with mode 0o600.
    """

    def __init__(self, access: AccessConfig, paths: PathsConfig, run_dir: Path):
        self._access = access
        self._paths = paths
        self._run_dir = run_dir

    def deny(self) -> list[str]:
        """Returns the deny patterns: `access.deny_read` and the closed part of the data folder."""
        data_dir = self._paths.data_dir
        spellings = list(dict.fromkeys([str(data_dir), os.path.realpath(data_dir)]))
        names = sorted(
            entry.name
            for entry in (data_dir.iterdir() if data_dir.is_dir() else [])
            if entry.name != self._paths.workspace_dir.name
        )
        entries = [
            pattern
            for name in names
            for spelling in spellings
            for pattern in (f"{spelling}/{name}", f"{spelling}/{name}/**")
        ]
        return list(dict.fromkeys([*self._access.deny_read, *entries]))

    def write(self, name: str) -> Path:
        """Writes `<run_dir>/policy/<name>.settings.json` and returns its absolute path."""
        path = self._run_dir / "policy" / f"{name}.settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        rules = [
            f"{tool}({_rule(pattern)})" for pattern in self.deny() for tool in ("Read", "Edit")
        ]
        rules += ["Bash(osascript:*)", "Bash(shortcuts:*)"]
        path.write_text(json.dumps({"permissions": {"deny": rules}}, indent=2) + "\n")
        os.chmod(path, 0o600)
        return path.resolve()


def _rule(pattern: str) -> str:
    if pattern == "~" or pattern.startswith("~/"):
        pattern = str(Path.home()) + pattern[1:]
    if pattern.startswith("/"):
        return "//" + pattern[1:]
    return pattern
