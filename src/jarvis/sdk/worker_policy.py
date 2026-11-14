import json
import os
from pathlib import Path

from jarvis.config.access_config import AccessConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.config.workers_config import WorkersConfig

WORKER_SANDBOX = False


class WorkerPolicy:
    """Writes the settings file that holds one session's deny rules and sandbox.

    `deny` is `access.deny_read` with Jarvis's data folder appended, by its path and its real
    path; a worker whose task writes inside a folder `jarvis_roots` names gets `access.deny_read`
    alone. The settings JSON holds `permissions.deny` with a `Read(...)` and an `Edit(...)` rule
    per deny pattern and the rules `Bash(osascript:*)` and `Bash(shortcuts:*)`; a writing
    worker's file also holds `sandbox` when `sandbox` is on (rule R2). Files are written with
    mode 0o600. The sandbox setting is `WORKER_SANDBOX`, off by the owner's decision (D-112).
    """

    def __init__(
        self, access: AccessConfig, workers: WorkersConfig, paths: PathsConfig, run_dir: Path
    ):
        data = str(paths.data_dir)
        real = os.path.realpath(paths.data_dir)
        self._own = list(dict.fromkeys([data, f"{data}/**", real, f"{real}/**"]))
        self._deny = [*access.deny_read, *self._own]
        self._run_dir = run_dir
        self._sandbox = WORKER_SANDBOX
        self._roots = [paths.config_dir.parent.resolve(), paths.data_dir.resolve()]
        self._trusted = [paths.config_dir.parent, *workers.trusted_folders]

    def deny(self, jarvis: bool = False) -> list[str]:
        """Returns the deny patterns for a session.

        The list is `access.deny_read` with the data folder, by path and by real path, or
        `access.deny_read` alone for `jarvis`.
        """
        if jarvis:
            return [pattern for pattern in self._deny if pattern not in self._own]
        return list(self._deny)

    def trusted(self) -> list[Path]:
        """Returns the folders whose project settings load.

        The folders are the Jarvis repository and `workers.trusted_folders`.
        """
        return list(self._trusted)

    def jarvis_roots(self) -> list[Path]:
        """Returns the folders whose writing tasks read Jarvis's own data."""
        return list(self._roots)

    def write(self, name: str, writes: bool, jarvis: bool = False) -> Path:
        """Writes `<run_dir>/policy/<name>.settings.json` and returns its absolute path."""
        path = self._run_dir / "policy" / f"{name}.settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        rules = [
            f"{tool}({_rule(pattern)})"
            for pattern in self.deny(jarvis=jarvis)
            for tool in ("Read", "Edit")
        ]
        rules += ["Bash(osascript:*)", "Bash(shortcuts:*)"]
        document: dict = {"permissions": {"deny": rules}}
        if writes and self._sandbox:
            document["sandbox"] = {"enabled": True, "allowUnsandboxedCommands": False}
        path.write_text(json.dumps(document, indent=2) + "\n")
        os.chmod(path, 0o600)
        return path.resolve()


def _rule(pattern: str) -> str:
    if pattern == "~" or pattern.startswith("~/"):
        pattern = str(Path.home()) + pattern[1:]
    if pattern.startswith("/"):
        return "//" + pattern[1:]
    return pattern
