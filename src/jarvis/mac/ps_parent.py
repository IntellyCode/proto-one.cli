import subprocess


class PsParent:
    """Reads the parent pid of a process from `ps`."""

    def __call__(self, pid: int) -> int:
        """Returns the parent pid of `pid`."""
        result = subprocess.run(
            ["ps", "-o", "ppid=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=True,
        )
        return int(result.stdout)
