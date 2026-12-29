import os
from pathlib import Path

from loguru import logger

HANDED = "JARVIS_LOCK_FD"
"""The environment variable that carries the held lock into the process replacing this one."""


class InstanceLock:
    """One Jarvis program at a time on one data folder.

    The operating system holds the lock on `<data_dir>/run/instance.lock` for as long as the
    process lives, however it ends; the file itself stays and means nothing on its own. A system
    or a disk that offers no such lock leaves every program free to start.

    Args:
        data_dir: The data folder the program works on.
    """

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / "run" / "instance.lock"
        self._fd: int | None = None

    def acquire(self, mode: str) -> str | None:
        """Takes the lock for a program running in `mode`.

        Returns:
            None when the program may run, else the line that names the running program.
        """
        try:
            import fcntl

            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = self._handed_over()
            if fd is None:
                fd = os.open(self._path, os.O_RDWR | os.O_CREAT, 0o600)
            self._fd = fd
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                running, _, pid = os.pread(fd, 100, 0).decode(errors="replace").partition(" ")
                self.release()
                return (
                    f"Jarvis already runs on {self._path.parents[1]} in {running} mode "
                    f"(process {pid}); quit it first"
                )
            os.ftruncate(fd, 0)
            os.pwrite(fd, f"{mode} {os.getpid()}".encode(), 0)
        except (ImportError, OSError) as error:
            logger.warning("Jarvis starts without its lock on {}: {}", self._path, error)
            self.release()
        return None

    def hand_over(self) -> dict[str, str]:
        """Keeps the lock held into the process that replaces this one.

        Returns:
            The environment that `os.execve` gives that process.
        """
        if self._fd is None:
            return dict(os.environ)
        os.set_inheritable(self._fd, True)
        return os.environ | {HANDED: str(self._fd)}

    def release(self) -> None:
        """Frees the lock; later calls return."""
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def _handed_over(self) -> int | None:
        """The descriptor the replaced process left, when it is this folder's lock file."""
        handed = os.environ.pop(HANDED, None)
        if handed is None:
            return None
        fd = int(handed)
        os.set_inheritable(fd, False)
        if self._path.exists() and os.path.samestat(os.fstat(fd), self._path.stat()):
            return fd
        os.close(fd)
        return None
