import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from loguru import logger

CHECK_TIMEOUT_S = 120.0
START_CHECK = """
import sys
from pathlib import Path
import jarvis.cli
import jarvis.app.jarvis_app
from jarvis.config import JarvisConfig
if files := sys.argv[1:]:
    JarvisConfig.load(*map(Path, files))
"""


class ReloadPreflight:
    """Checks that Jarvis on disk would start before a reload closes the running one.

    `check` runs `uv sync` in `project` when its `pyproject.toml` changed since this object was
    built, then imports `jarvis.cli` and the app and loads what a new process would load, in an
    isolated interpreter subprocess: the `settings` files of this run, the defaults first, and the
    `local.yaml` beside the defaults when the run holds the defaults alone and that file exists by
    now.
    """

    def __init__(self, project: Path, settings: Sequence[Path] = ()) -> None:
        self._settings = settings
        self._project = project
        self._pyproject = project / "pyproject.toml"
        self._built_mtime = self._mtime()

    async def check(self) -> str | None:
        """Returns the last line of the error output, or None when Jarvis would start."""
        if self._mtime() != self._built_mtime:
            error = await self._run("uv", "sync")
            if error is not None:
                return error
            self._built_mtime = self._mtime()
        settings = list(self._settings)
        if len(settings) == 1 and (local := settings[0].with_name("local.yaml")).exists():
            settings.append(local)
        return await self._run(sys.executable, "-I", "-c", START_CHECK, *map(str, settings))

    def _mtime(self) -> float:
        return self._pyproject.stat().st_mtime if self._pyproject.exists() else 0.0

    async def _run(self, *command: str) -> str | None:
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=self._project,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(process.communicate(), CHECK_TIMEOUT_S)
        except TimeoutError:
            process.kill()
            await process.wait()
            return f"`{command[0]}` ran past {CHECK_TIMEOUT_S:.0f} s"
        if process.returncode == 0:
            return None
        lines = stderr.decode(errors="replace").strip().splitlines()
        logger.warning("Reload check {} failed: {}", command, lines)
        return lines[-1] if lines else f"`{command[0]}` exited with {process.returncode}"
