import asyncio
import os
import select
from pathlib import Path

DIR_FLAGS = select.KQ_NOTE_WRITE | select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME
FILE_FLAGS = (
    select.KQ_NOTE_WRITE
    | select.KQ_NOTE_EXTEND
    | select.KQ_NOTE_DELETE
    | select.KQ_NOTE_RENAME
    | select.KQ_NOTE_ATTRIB
)


class DirectoryWatch:
    """Wakes `wait` when a watched file in a directory changes, using macOS kqueue.

    `set_files` names the files to watch. A change is a write to, or the replacement or removal of,
    one of them, or an entry added or renamed in the directory. The watch holds the directory and
    one open descriptor per named file that exists; with no names it holds nothing. The kqueue
    descriptor registers with the running event loop, so a wake costs nothing while the files are
    quiet. A missing or vanished directory is armed at the first `wait` timeout after it exists, and
    that wait returns True. `wait` returns once changes have been quiet for `debounce_s` seconds, so
    a burst of writes gives one wake. `start` opens the kqueue and `stop` closes every descriptor.
    """

    def __init__(self, directory: Path, debounce_s: float) -> None:
        self._directory = directory
        self._debounce_s = debounce_s
        self._queue: select.kqueue | None = None
        self._dir_fd = -1
        self._wanted: set[str] = set()
        self._files: dict[str, tuple[int, int]] = {}
        self._changed = asyncio.Event()

    def start(self) -> None:
        """Opens the kqueue on the running event loop and arms the directory when it exists."""
        self._queue = select.kqueue()
        asyncio.get_running_loop().add_reader(self._queue.fileno(), self._drain)
        self._arm_directory()

    @property
    def watched(self) -> list[str]:
        """The names of the files held open, sorted."""
        return sorted(self._files)

    def set_files(self, names: set[str]) -> None:
        """Sets the file names to watch; an empty set releases every descriptor."""
        self._wanted = set(names)
        if self._queue is None:
            return
        if not self._wanted:
            self._disarm()
        elif not self._arm_directory():
            self._sync_files()

    def stop(self) -> None:
        """Closes the watch and every descriptor it holds."""
        if self._queue is None:
            return
        asyncio.get_running_loop().remove_reader(self._queue.fileno())
        self._disarm()
        self._queue.close()
        self._queue = None

    async def wait(self, timeout: float) -> bool:
        """Returns True after a debounced change and False after `timeout` seconds of quiet."""
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except TimeoutError:
            return self._arm_directory()
        await asyncio.sleep(self._debounce_s)
        self._changed.clear()
        return True

    def _drain(self) -> None:
        assert self._queue is not None
        events = self._queue.control(None, 64, 0)
        gone = any(
            e.ident == self._dir_fd and e.fflags & (select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME)
            for e in events
        )
        if gone:
            self._disarm()
            self._arm_directory()
        else:
            self._sync_files()
        self._changed.set()

    def _arm_directory(self) -> bool:
        if self._dir_fd >= 0 or not self._wanted:
            return False
        try:
            self._dir_fd = os.open(self._directory, os.O_RDONLY)
        except OSError:
            return False
        self._arm(self._dir_fd, DIR_FLAGS)
        self._sync_files()
        return True

    def _disarm(self) -> None:
        for fd, _ in self._files.values():
            os.close(fd)
        self._files.clear()
        if self._dir_fd >= 0:
            os.close(self._dir_fd)
            self._dir_fd = -1

    def _sync_files(self) -> None:
        try:
            entries = [
                e
                for e in os.scandir(self._directory)
                if e.name in self._wanted and e.is_file(follow_symlinks=False)
            ]
        except OSError:
            self._disarm()
            return
        inodes: dict[str, int] = {}
        for entry in entries:
            try:
                inodes[entry.name] = entry.stat(follow_symlinks=False).st_ino
            except OSError:
                continue
        for name, (fd, ino) in list(self._files.items()):
            if inodes.get(name) != ino:
                os.close(fd)
                del self._files[name]
        for name, ino in inodes.items():
            if name in self._files:
                continue
            try:
                fd = os.open(self._directory / name, os.O_RDONLY)
            except OSError:
                continue
            self._files[name] = (fd, ino)
            self._arm(fd, FILE_FLAGS)

    def _arm(self, fd: int, flags: int) -> None:
        assert self._queue is not None
        event = select.kevent(
            fd,
            select.KQ_FILTER_VNODE,
            select.KQ_EV_ADD | select.KQ_EV_CLEAR,
            flags,
        )
        self._queue.control([event], 0, 0)
