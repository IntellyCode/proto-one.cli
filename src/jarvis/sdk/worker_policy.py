import json
import os
from pathlib import Path

from jarvis.config.access_config import AccessConfig
from jarvis.config.paths_config import PathsConfig


class WorkerPolicy:
    """Writes the settings file that holds one session's deny rules.

    `deny` is `access.deny_read` with Jarvis's data folder appended, by its path and its real
    path. The settings JSON holds `permissions.deny` with a `Read(...)` and an `Edit(...)` rule
    per deny pattern and the rules `Bash(osascript:*)` and `Bash(shortcuts:*)`. Files are written
    with mode 0o600.
    """

    def __init__(self, access: AccessConfig, paths: PathsConfig, run_dir: Path):
        data = str(paths.data_dir)
        real = os.path.realpath(paths.data_dir)
        own = list(dict.fromkeys([data, f"{data}/**", real, f"{real}/**"]))
        self._deny = [*access.deny_read, *own]
        self._run_dir = run_dir

    def deny(self) -> list[str]:
        """Returns the deny patterns: `access.deny_read` with the data folder."""
        return list(self._deny)

    def write(self, name: str) -> Path:
        """Writes `<run_dir>/policy/<name>.settings.json` and returns its absolute path."""
        path = self._run_dir / "policy" / f"{name}.settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        rules = [f"{tool}({_rule(pattern)})" for pattern in self._deny for tool in ("Read", "Edit")]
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
