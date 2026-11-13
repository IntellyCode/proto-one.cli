import asyncio
import sys
from pathlib import Path

from loguru import logger

CHECK_TIMEOUT_S = 120.0
IMPORT_CHECK = "import jarvis.cli"


class ReloadPreflight:
    """Checks that the code on disk imports before a reload closes the running Jarvis.

    `check` runs `uv sync` in `project` when its `pyproject.toml` changed since this object was
    built, then imports `jarvis.cli` in an isolated interpreter subprocess.
    """

    def __init__(self, project: Path) -> None:
        self._project = project
        self._pyproject = project / "pyproject.toml"
        self._built_mtime = self._mtime()

    async def check(self) -> str | None:
        """Returns the last line of the error output, or None when the new code imports."""
        if self._mtime() != self._built_mtime:
            error = await self._run("uv", "sync")
            if error is not None:
                return error
            self._built_mtime = self._mtime()
        return await self._run(sys.executable, "-I", "-c", IMPORT_CHECK)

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
