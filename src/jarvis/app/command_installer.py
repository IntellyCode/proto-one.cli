from pathlib import Path

MARKER = "# jarvis launcher, written by `jarvis install-command`"


class CommandInstaller:
    """Writes the `jarvis` launcher that starts this installation from any folder.

    The launcher is a shell script that runs `uv run --project <project> jarvis` with every
    argument passed on, so each start uses the project's own environment, configuration and data
    folder from any folder, and relative paths in the arguments keep meaning the folder the
    command was typed in. Its second line is `MARKER`. `install(target)`
    writes the script with mode 755 to `target`, replacing an earlier launcher that carries the
    marker, and refuses a different file already at `target`.
    """

    def __init__(self, project: Path):
        self._project = project.resolve()

    def script(self) -> str:
        """Returns the launcher's text."""
        return f'#!/bin/sh\n{MARKER}\nexec uv run --project "{self._project}" jarvis "$@"\n'

    def install(self, target: Path) -> str:
        """Writes the launcher to `target` and returns one line naming where it went.

        Raises:
            FileExistsError: `target` holds a file that lacks the launcher's marker.
        """
        if target.exists() and MARKER not in target.read_text(encoding="utf-8", errors="replace"):
            raise FileExistsError(f"{target} holds another program; the launcher leaves it")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.script(), encoding="utf-8")
        target.chmod(0o755)
        return f"jarvis: launcher written to {target}; `jarvis` now starts {self._project}"
