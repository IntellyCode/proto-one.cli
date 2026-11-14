import asyncio
import os
import threading
from collections.abc import Sequence
from datetime import UTC, datetime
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


async def test_inside_keeps_the_hits_in_those_folders(tmp_path: Path):
    root = tmp_path / "home"
    x = write(root, "a/x.md")
    y = write(root, "b/y.md")
    command = script(tmp_path, f"printf '%s\\n' {x} {y}")
    found = await search(root, command).find("q", inside=[root / "a"])
    assert paths(found) == [str(x)]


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


async def test_a_name_matches_one_alternative_of_or_words(tmp_path: Path):
    root = tmp_path / "home"
    book = write(root, "books/Robust-Control.pdf")
    note = write(root, "notes/a.md")
    command = script(tmp_path, f"printf '%s\\n' {note} {book}")
    found = await search(root, command).find("urn models OR robust control")
    assert paths(found) == [str(book), str(note)]


async def test_folders_are_kept_with_their_kind(tmp_path: Path):
    root = tmp_path / "home"
    folder = root / "notes"
    folder.mkdir(parents=True)
    command = script(tmp_path, f"printf '%s\\n' {folder}")
    found = await search(root, command).find("q")
    assert found.entries[0].kind == "folder"
    assert found.entries[0].size is None
    assert found.total == 1


async def test_find_returns_the_top_and_the_total(tmp_path: Path):
    root = tmp_path / "home"
    notes = [write(root, f"notes/note-{index:02d}.md") for index in range(10)]
    command = script(tmp_path, "printf '%s\\n' " + " ".join(str(note) for note in notes))
    found = await search(root, command, top=3).find("q")
    assert len(found.entries) == 3
    assert found.total == 10


async def test_a_folder_becomes_the_onlyin_argument(tmp_path: Path):
    root = tmp_path / "home"
    root.mkdir()
    args = tmp_path / "args.txt"
    command = script(tmp_path, f"printf '%s\\n' \"$@\" > {args}")
    await search(root, command).find("x", folder=root / "Programs")
    assert args.read_text().splitlines() == ["-onlyin", str(root / "Programs"), "x"]


async def test_find_stats_on_a_worker_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "home"
    a = write(root, "a.md")
    b = write(root, "b.md")
    finder = search(root, script(tmp_path, f"printf '%s\\n' {a} {b}"))
    records: list[bool] = []
    main_stat = file_search.os.stat

    def recording(path, *args, **kwargs):
        if str(path).startswith(str(root)):
            records.append(threading.current_thread() is threading.main_thread())
        return main_stat(path, *args, **kwargs)

    monkeypatch.setattr(file_search.os, "stat", recording)
    await finder.find("q")
    assert records
    assert not any(records)


async def test_each_hit_once_in_order(tmp_path: Path):
    root = tmp_path / "home"
    a = write(root, "a.md")
    b = write(root, "b.md")
    c = write(root, "c.md")
    stamp(c, 300)
    stamp(a, 200)
    stamp(b, 100)
    command = script(tmp_path, f"printf '%s\\n' {c} {a} {c} {b}")
    assert paths(await search(root, command).find("q")) == [str(c), str(a), str(b)]


async def test_a_search_past_its_time_keeps_what_arrived_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "home"
    note = write(root, "a.md")
    pid_file = tmp_path / "pid"
    command = script(
        tmp_path,
        f"echo $$ > {pid_file}\nprintf '%s\\n' {note}\nexec tail -f /dev/null",
    )
    finder = search(root, command)
    monkeypatch.setattr(file_search, "SEARCH_S", 0.5)
    found = await asyncio.wait_for(finder.find("q"), 5)
    assert paths(found) == [str(note)]
    assert found.total == 1
    assert found.status == "timed_out"
    assert not alive(int(pid_file.read_text()))


async def test_hits_past_the_guard_keep_the_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "home"
    a = write(root, "a.md")
    b = write(root, "b.md")
    c = write(root, "c.md")
    stamp(a, 200)
    stamp(b, 100)
    pid_file = tmp_path / "pid"
    command = script(
        tmp_path,
        f"echo $$ > {pid_file}\nprintf '%s\\n' {a} {b} {c}\nexec tail -f /dev/null",
    )
    finder = search(root, command)
    monkeypatch.setattr(file_search, "HITS_GUARD", 2)
    found = await finder.find("q")
    assert paths(found) == [str(a), str(b)]
    assert found.status == "guarded"
    assert not alive(int(pid_file.read_text()))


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


async def test_listing_caps_at_list_top_and_counts_all(tmp_path: Path):
    root = tmp_path / "home"
    for index in range(5):
        write(root, f"box/n{index}.md")
    found = await search(root, script(tmp_path, "exit 0"), list_top=2).listing(root / "box")
    assert len(found.entries) == 2
    assert found.total == 5


async def test_listing_reads_at_most_list_guard_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "home"
    for index in range(5):
        write(root, f"box/n{index}.md")
    finder = search(root, script(tmp_path, "exit 0"))
    monkeypatch.setattr(file_search, "LIST_GUARD", 2)
    found = await finder.listing(root / "box")
    assert len(found.entries) == 2
    assert found.total == 2
    assert found.status == "guarded"


async def test_listing_a_file_raises_oserror(tmp_path: Path):
    root = tmp_path / "home"
    note = write(root, "box/a.md")
    with pytest.raises(OSError):
        await search(root, script(tmp_path, "exit 0")).listing(note)


async def test_holds_applies_the_rules_to_one_path(tmp_path: Path):
    root = tmp_path / "home"
    (root / "notes").mkdir(parents=True)
    finder = search(root, script(tmp_path, "exit 0"))
    assert await finder.holds(root / "notes") is True
    assert await finder.holds(Path("/etc")) is False
    assert await finder.holds(root / ".config") is False
    assert await finder.holds(root / "a", inside=[root / "b"]) is False


async def test_recent_passes_the_attribute_and_the_window(tmp_path: Path):
    root = tmp_path / "home"
    root.mkdir()
    args = tmp_path / "args.txt"
    command = script(tmp_path, f"printf '%s\\n' \"$@\" > {args}")
    await search(root, command).recent()
    assert args.read_text().splitlines() == [
        "-onlyin",
        str(root),
        "-attr",
        "kMDItemLastUsedDate",
        "kMDItemLastUsedDate >= $time.today(-14)",
    ]


async def test_recent_orders_by_the_opened_date_newest_first(tmp_path: Path):
    root = tmp_path / "home"
    tenth = write(root, "notes/tenth.md")
    thirteenth = write(root, "notes/thirteenth.md")
    never = write(root, "notes/never.md")
    command = script(
        tmp_path,
        "printf '%s\\n' "
        f"'{tenth}   kMDItemLastUsedDate = 2026-11-10 09:00:00 +0000' "
        f"'{thirteenth}   kMDItemLastUsedDate = 2026-11-13 09:00:00 +0000' "
        f"'{never}   kMDItemLastUsedDate = (null)'",
    )
    found = await search(root, command).recent()
    assert paths(found) == [str(thirteenth), str(tenth), str(never)]
    assert found.entries[0].opened == datetime(2026, 11, 13, 9, tzinfo=UTC).timestamp()
    assert found.entries[2].opened is None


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
    found = await search(
        root, command, leave_out=[root / "data"], deny=["**/secrets/**"]
    ).recent()
    assert paths(found) == [str(notes)]
    assert found.entries[0].kind == "folder"


async def test_recent_returns_the_top_and_the_total(tmp_path: Path):
    root = tmp_path / "home"
    notes = [write(root, f"notes/note-{index}.md") for index in range(5)]
    printed = " ".join(
        f"'{note}   kMDItemLastUsedDate = 2026-11-13 09:00:00 +0000'" for note in notes
    )
    command = script(tmp_path, f"printf '%s\\n' {printed}")
    found = await search(root, command, top=2).recent()
    assert len(found.entries) == 2
    assert found.total == 5


async def test_a_path_holding_three_spaces_still_parses(tmp_path: Path):
    root = tmp_path / "home"
    note = write(root, "notes/a   b.md")
    command = script(
        tmp_path,
        f"printf '%s\\n' '{note}   kMDItemLastUsedDate = 2026-11-13 09:00:00 +0000'",
    )
    found = await search(root, command).recent()
    assert paths(found) == [str(note)]
    assert found.entries[0].opened is not None


async def test_folders_named_keeps_folders_under_the_rules(tmp_path: Path):
    root = tmp_path / "home"
    concepts = root / "team/wiki/concepts"
    concepts.mkdir(parents=True)
    page = write(root, "team/wiki/notes.md")
    args = tmp_path / "args.txt"
    command = script(
        tmp_path,
        f"printf '%s\\n' \"$@\" > {args}\nprintf '%s\\n' {concepts} {page} /etc",
    )
    found = await search(root, command).folders_named(["concepts", "sources"])
    assert paths(found) == [str(concepts)]
    assert found.entries[0].kind == "folder"
    assert found.status == "complete"
    query = args.read_text().splitlines()[-1]
    assert 'kMDItemFSName == "concepts"' in query
    assert 'kMDItemFSName == "sources"' in query
    assert 'kMDItemContentType == "public.folder"' in query
