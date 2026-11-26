import asyncio
import os


class ProcessRss:
    """Reads the resident memory of Jarvis's child processes through `ps`."""

    async def children(self) -> dict[int, int]:
        """Returns the resident size in KiB of each child process of this process, by pid."""
        process = await asyncio.create_subprocess_exec(
            "ps",
            "-A",
            "-o",
            "pid=,ppid=,rss=",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await process.communicate()
        sizes: dict[int, int] = {}
        for line in out.decode().splitlines():
            pid, ppid, rss = (int(field) for field in line.split())
            if ppid == os.getpid() and pid != process.pid:
                sizes[pid] = rss
        return sizes
