import asyncio
import os
from collections.abc import Sequence
from pathlib import Path

import pytest

from jarvis.contracts import FoundFiles
from jarvis.places import file_search
from jarvis.places.file_search import FileSearch


def script(tmp_path: Path, body: str) -> str:
    path = tmp_path / "search.sh"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return str(path)


def search(
    root: Path,
    command: str,
    leave_out: Sequence[Path] = (),
    deny: Sequence[str] = (),
    top: int = 15,
    list_top: int = 50,
    recent_days: int = 14,
) -> FileSearch:
    return FileSearch(root, list(leave_out), list(deny), top, list_top, recent_days, command)


def write(root: Path, relative: str, text: str = "") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def stamp(path: Path, when: float):
    os.utime(path, (when, when))


def paths(found: FoundFiles) -> list[str]:
    return [entry.path for entry in found.entries]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def test_find_passes_onlyin_the_root_and_the_query(tmp_path: Path):
    root = tmp_path / "home"
    root.mkdir()
    args = tmp_path / "args.txt"
    command = script(tmp_path, f"printf '%s\\n' \"$@\" > {args}")
    found = await search(root, command).find("urn models")
    assert found.entries == []
    assert found.total == 0
    assert found.status == "complete"
    assert args.read_text().splitlines() == ["-onlyin", str(root), "urn models"]


async def test_a_word_starting_with_a_dash_reaches_the_query_argument(tmp_path: Path):
    root = tmp_path / "home"
    root.mkdir()
    args = tmp_path / "args.txt"
    command = script(tmp_path, f"printf '%s\\n' \"$@\" > {args}")
    found = await search(root, command).find("-live")
    assert found.status == "complete"
    assert args.read_text().splitlines() == ["-onlyin", str(root), "(-live)"]


async def test_hits_outside_the_root_are_dropped(tmp_path: Path):
    root = tmp_path / "home"
    note = write(root, "notes/a.md")
    command = script(tmp_path, f"printf '%s\\n' /etc/hosts {note}")
    assert paths(await search(root, command).find("q")) == [str(note)]


async def test_left_out_folders_hidden_folders_and_dotted_names_are_dropped(tmp_path: Path):
    root = tmp_path / "home"
    repo = write(root, "repo/r.md")
    hidden = write(root, ".config/c.md")
    cached = write(root, "notes/.cache/d.md")
    box = write(root, "Box/claude/x.md")
    (root / ".claude").symlink_to(root / "Box" / "claude")
    note = write(root, "notes/a.md")
    command = script(tmp_path, f"printf '%s\\n' {repo} {hidden} {cached} {box} {note}")
    found = await search(root, command, leave_out=[root / "repo"]).find("q")
    assert paths(found) == [str(note)]


async def test_deny_patterns_drop_credentials(tmp_path: Path):
    root = tmp_path / "home"
    key = write(root, "work/secrets/key.md")
    plan = write(root, "work/plan.md")
    command = script(tmp_path, f"printf '%s\\n' {key} {plan}")
    found = await search(root, command, deny=["**/.ssh/**", "**/secrets/**"]).find("q")
    assert paths(found) == [str(plan)]


async def test_names_holding_the_words_come_first_newest_first(tmp_path: Path):
    root = tmp_path / "home"
    lecture = write(root, "notes/physics-lecture.md")
    old = write(root, "notes/old-physics.md")
    diary = write(root, "notes/diary.md")
    plans = write(root, "notes/plans.md")
    stamp(lecture, 100)
    stamp(old, 50)
    stamp(diary, 300)
    stamp(plans, 200)
    command = script(tmp_path, f"printf '%s\\n' {diary} {plans} {old} {lecture}")
    found = await search(root, command).find("physics")
    assert paths(found) == [str(lecture), str(old), str(diary), str(plans)]


class StalledProcess:
    """A search process whose output holds one line and never ends."""

    def __init__(self, line: str):
        self.stdout = asyncio.StreamReader()
        self.stdout.feed_data(f"{line}\n".encode())
        self.returncode: int | None = None
        self.killed = False

    def kill(self):
        """Ends the process."""
        self.killed = True
        self.returncode = -9

    async def wait(self):
        """Returns the exit code."""
        return self.returncode


async def test_a_search_past_its_time_keeps_what_arrived_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "home"
    note = write(root, "a.md")
    process = StalledProcess(str(note))

    async def spawn(*args, **kwargs):
        return process

    monkeypatch.setattr(file_search.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(file_search, "SEARCH_S", 0.05)
    found = await search(root, "mdfind").find("q")
    assert paths(found) == [str(note)]
    assert found.total == 1
    assert found.status == "timed_out"
    assert process.killed


async def test_a_cancelled_search_ends_its_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "home"
    root.mkdir()
    command = script(tmp_path, "exec tail -f /dev/null")
    processes: list[asyncio.subprocess.Process] = []
    created = asyncio.Event()
    create = file_search.asyncio.create_subprocess_exec

    async def recording(*args, **kwargs):
        process = await create(*args, **kwargs)
        processes.append(process)
        created.set()
        return process

    monkeypatch.setattr(file_search.asyncio, "create_subprocess_exec", recording)
    task = asyncio.create_task(search(root, command).find("q"))
    await asyncio.wait_for(created.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert processes[0].returncode is not None


async def test_listing_returns_a_folders_entries_newest_first_under_the_rules(tmp_path: Path):
    root = tmp_path / "home"
    box = root / "box"
    b = write(root, "box/b.md")
    a = write(root, "box/a.md")
    write(root, "box/.hidden.md")
    sub = box / "sub"
    sub.mkdir()
    write(root, "box/secret.md")
    stamp(b, 100)
    stamp(a, 300)
    stamp(sub, 200)
    found = await search(root, script(tmp_path, "exit 0"), deny=["**/secret.md"]).listing(box)
    assert paths(found) == [str(a), str(sub), str(b)]
    assert found.entries[1].kind == "folder"
    assert found.total == 3
    assert found.status == "complete"


async def test_holds_applies_the_rules_to_one_path(tmp_path: Path):
    root = tmp_path / "home"
    (root / "notes").mkdir(parents=True)
    finder = search(root, script(tmp_path, "exit 0"))
    assert await finder.holds(root / "notes") is True
    assert await finder.holds(Path("/etc")) is False
    assert await finder.holds(root / ".config") is False
    assert await finder.holds(root / "a", inside=[root / "b"]) is False


async def test_recent_keeps_folders_and_applies_the_rules(tmp_path: Path):
    root = tmp_path / "home"
    notes = root / "notes"
    notes.mkdir(parents=True)
    data = write(root, "data/d.md")
    cached = write(root, ".cache/c.md")
    key = write(root, "work/secrets/key.md")
    printed = " ".join(
        f"'{path}   kMDItemLastUsedDate = 2026-11-13 09:00:00 +0000'"
        for path in (notes, data, cached, key)
    )
    command = script(tmp_path, f"printf '%s\\n' {printed}")
    found = await search(root, command, leave_out=[root / "data"], deny=["**/secrets/**"]).recent()
    assert paths(found) == [str(notes)]
    assert found.entries[0].kind == "folder"
