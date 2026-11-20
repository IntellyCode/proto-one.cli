import asyncio
import os
import subprocess


class ProcessCheck:
    """Tells whether a pid still runs the process that started at a given time."""

    async def alive(self, pid: int, proc_start: str) -> bool:
        """Checks the pid and its start time.

        Args:
            pid: The process id.
            proc_start: The start time as `ps -o lstart=` prints it under `TZ=UTC`.

        Returns:
            True when the pid exists and its start time equals `proc_start`.
        """
        return await asyncio.to_thread(self._alive, pid, proc_start)

    def _alive(self, pid: int, proc_start: str) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        out = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "TZ": "UTC"},
        ).stdout
        return out.split() == proc_start.split()
