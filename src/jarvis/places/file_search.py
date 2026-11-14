import asyncio
import os
import stat
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Literal

from loguru import logger

from jarvis.contracts import FileEntry, FoundFiles

SEARCH_S = 10.0
HITS_GUARD = 5_000
LIST_GUARD = 5_000
OPENED = "kMDItemLastUsedDate"


class FileSearch:
    """Finds files and folders under the root through the macOS Spotlight index, and lists folders.

    `find(words, folder, inside)` runs `mdfind -onlyin <folder or root> <words>`, reads its output
    as it arrives within `SEARCH_S` seconds and keeps the first `HITS_GUARD` paths.
    `listing(folder, inside)` reads the first `LIST_GUARD` names of one folder.
    `recent(folder, inside)` returns the files and folders the owner opened within `recent_days`
    days, newest opened first, from `mdfind -attr kMDItemLastUsedDate`. `folders_named(names)`
    finds the folders under the root whose name is one of `names`. A path stays when its real path
    lies inside the root's real path, outside every folder of `leave_out` and every hidden folder
    directly inside the root (each by its real path), below the root through names that start
    without a dot, outside every pattern of `deny` by its path or its real path, and inside one of
    the folders of `inside` by real path when `inside` is given; `holds(path, inside)` applies the
    same rules to one path. A search orders its hits names first: hits whose name contains every
    word of one alternative of `words` (alternatives split at `OR`), newest first, then the rest,
    newest first, and returns the first `top` with the total. A listing orders entries newest first
    and returns the first `list_top` with the total. The rules, the stat calls and the sorting run
    on a worker thread. Every result carries its status: `guarded` when its runaway guard stopped
    the work, `timed_out` when a search ran past `SEARCH_S` seconds and kept the paths that
    arrived, and `complete` when the work finished.
    """

    def __init__(
        self,
        root: Path,
        leave_out: list[Path],
        deny: list[str],
        top: int,
        list_top: int,
        recent_days: int,
        command: str = "mdfind",
    ):
        self._root = root
        self._real_root = os.path.realpath(root)
        self._leave_out = [os.path.realpath(folder) for folder in leave_out]
        self._deny = [
            str(Path.home()) + p[1:] if p == "~" or p.startswith("~/") else p for p in deny
        ]
        self._top = top
        self._list_top = list_top
        self._recent_days = recent_days
        self._command = command

    async def find(
        self, words: str, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Returns the first `top` matches for `words`, the total and the status.

        Spotlight searches `folder`, or the root when it is None. Hits whose name contains the
        words come first, newest first by modification time, then hits matching by content alone,
        newest first.
        """
        lines, status = await self._search(words, folder or self._root)
        entries = await asyncio.to_thread(self._found, lines, words, inside)
        return FoundFiles(entries=entries[: self._top], total=len(entries), status=status)

    async def listing(self, folder: Path, inside: list[Path] | None = None) -> FoundFiles:
        """Returns the first `list_top` entries of `folder` under the rules, with the status.

        The entries come newest first, and the total counts every entry that stays.

        Raises:
            OSError: `folder` fails to open as a folder.
        """
        entries, status = await asyncio.to_thread(self._listed, folder, inside)
        return FoundFiles(entries=entries[: self._list_top], total=len(entries), status=status)

    async def holds(self, path: Path, inside: list[Path] | None = None) -> bool:
        """Returns whether `path` lies inside the root under the rules, and inside `inside`."""
        return bool(await asyncio.to_thread(self._kept, [str(path)], inside))

    async def recent(
        self, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Returns the first `top` files and folders the owner opened within `recent_days` days.

        The entries come newest opened first, with the total and the status.
        """
        lines, status = await self._search(
            f"{OPENED} >= $time.today(-{self._recent_days})", folder or self._root, OPENED
        )
        entries = await asyncio.to_thread(self._opened, lines, inside)
        return FoundFiles(entries=entries[: self._top], total=len(entries), status=status)

    async def folders_named(self, names: list[str]) -> FoundFiles:
        """Returns every folder under the root whose name is one of `names`, newest first.

        The status says whether the Spotlight query finished or stopped at its guard or its time.
        """
        query = (
            "("
            + " || ".join(f'kMDItemFSName == "{name}"' for name in names)
            + ') && kMDItemContentType == "public.folder"'
        )
        lines, status = await self._search(query, self._root)
        entries = await asyncio.to_thread(self._found, lines, "", None)
        folders = [entry for entry in entries if entry.kind == "folder"]
        return FoundFiles(entries=folders, total=len(folders), status=status)

    async def _search(
        self, query: str, folder: Path, attribute: str | None = None
    ) -> tuple[list[str], Literal["complete", "guarded", "timed_out"]]:
        if query.startswith("-"):
            query = f"({query})"
        arguments = ["-onlyin", str(folder)]
        if attribute is not None:
            arguments += ["-attr", attribute]
        arguments.append(query)
        process = await asyncio.create_subprocess_exec(
            self._command,
            *arguments,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        lines: list[str] = []
        try:
            async with asyncio.timeout(SEARCH_S):
                while len(lines) < HITS_GUARD:
                    out = await process.stdout.readline()
                    if out == b"":
                        break
                    line = out.decode(errors="replace").strip("\n")
                    if line:
                        lines.append(line)
        except TimeoutError:
            logger.warning("File search for {!r} ran past {} s", query, SEARCH_S)
            return lines, "timed_out"
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if len(lines) >= HITS_GUARD:
            logger.info("File search for {!r} stopped at {} paths", query, HITS_GUARD)
            return lines, "guarded"
        await process.wait()
        return lines, "complete"

    def _found(self, lines: list[str], words: str, inside: list[Path] | None) -> list[FileEntry]:
        kept = self._kept(lines, inside)
        alternatives: list[list[str]] = []
        for part in words.split(" OR "):
            alternative = [word.strip('"').casefold() for word in part.split()]
            if alternative:
                alternatives.append(alternative)
        named_entries: list[tuple[FileEntry, bool]] = []
        for line in kept:
            entry = self._entry(line)
            if entry is None:
                continue
            name = os.path.basename(line).casefold()
            named = any(all(word in name for word in alternative) for alternative in alternatives)
            named_entries.append((entry, named))
        named_entries.sort(key=lambda item: (not item[1], -item[0].modified))
        return [entry for entry, _ in named_entries]

    def _opened(self, lines: list[str], inside: list[Path] | None) -> list[FileEntry]:
        values: dict[str, float | None] = {}
        for line in lines:
            path, separator, value = line.rpartition(f"   {OPENED} = ")
            if not separator:
                values[line] = None
                continue
            try:
                values[path] = datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z").timestamp()
            except ValueError:
                values[path] = None
        entries = [self._entry(path) for path in self._kept(list(values), inside)]
        opened = [
            entry.model_copy(update={"opened": values[entry.path]})
            for entry in entries
            if entry is not None
        ]
        return sorted(
            opened,
            key=lambda entry: (entry.opened is None, -(entry.opened or 0.0), -entry.modified),
        )

    def _listed(
        self, folder: Path, inside: list[Path] | None
    ) -> tuple[list[FileEntry], Literal["complete", "guarded"]]:
        names = os.listdir(folder)
        paths = [os.path.join(folder, name) for name in names[:LIST_GUARD]]
        entries = [self._entry(line) for line in self._kept(paths, inside)]
        listed = sorted(
            (entry for entry in entries if entry is not None),
            key=lambda entry: -entry.modified,
        )
        return listed, "guarded" if len(names) > LIST_GUARD else "complete"

    def _entry(self, path: str) -> FileEntry | None:
        try:
            info = os.stat(path)
        except OSError:
            return None
        is_folder = stat.S_ISDIR(info.st_mode)
        return FileEntry(
            path=path,
            kind="folder" if is_folder else "file",
            size=None if is_folder else info.st_size,
            modified=info.st_mtime,
        )

    def _kept(self, lines: list[str], inside: list[Path] | None) -> list[str]:
        left = list(self._leave_out)
        try:
            with os.scandir(self._root) as scanned:
                for entry in scanned:
                    if entry.name.startswith(".") and entry.is_dir():
                        left.append(os.path.realpath(entry.path))
        except OSError:
            left = self._leave_out
        folders = None if inside is None else [os.path.realpath(folder) for folder in inside]
        kept: list[str] = []
        seen: set[str] = set()
        for line in lines:
            real = os.path.realpath(line)
            if real in seen:
                continue
            if os.path.commonpath([real, self._real_root]) != self._real_root:
                continue
            relative = os.path.relpath(real, self._real_root)
            if any(part.startswith(".") for part in PurePosixPath(relative).parts):
                continue
            if any(os.path.commonpath([real, out]) == out for out in left):
                continue
            if any(
                PurePosixPath(spelling).full_match(pattern)
                for spelling in (line, real)
                for pattern in self._deny
            ):
                continue
            if folders is not None and not any(
                os.path.commonpath([real, folder]) == folder for folder in folders
            ):
                continue
            seen.add(real)
            kept.append(line)
        return kept
