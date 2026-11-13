import os
from pathlib import Path
from types import SimpleNamespace

from jarvis.heartbeat import document_picker
from jarvis.heartbeat.document_picker import REFRESH_S, DocumentPicker
from jarvis.heartbeat.folder_walk import FolderWalk
from jarvis.memory.heartbeat_log import HeartbeatLog
from tests.fakes.fake_embedder import FakeEmbedder
from tests.heartbeat.samples import record

NOW = 1_800_000_000.0
DAY = 86_400.0
DAYS = 14


class Clock:
    """A clock whose time a test sets."""

    def __init__(self, now: float = NOW) -> None:
        self.now = now

    def __call__(self) -> float:
        """Returns the time the test set."""
        return self.now


class Turns:
    """`TurnLog` stand-in with scripted turns."""

    def __init__(self, said: list[tuple[str, str]]) -> None:
        self._said = said

    async def recent(self, n: int) -> list[SimpleNamespace]:
        """Returns the last `n` turns as records with a speaker and a text."""
        return [SimpleNamespace(speaker=speaker, text=text) for speaker, text in self._said[-n:]]


def picker(
    root: Path,
    log: HeartbeatLog,
    turns: Turns,
    clock: Clock | None = None,
    leave_out: list[Path] | None = None,
    deny: list[str] | None = None,
) -> DocumentPicker:
    return DocumentPicker(
        root,
        lambda: ["Wiki"],
        FolderWalk(6),
        log,
        turns,
        FakeEmbedder(),
        DAYS,
        clock=clock or Clock(),
        leave_out=leave_out or [],
        deny=deny or [],
    )


def write(root: Path, page: str, mtime: float) -> None:
    path = root / page
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {page}\n")
    os.utime(path, (mtime, mtime))


async def test_undirected_picks_a_recent_document_outside_the_wikis(tmp_path, log):
    write(tmp_path, "Wiki/wiki/concepts/page.md", NOW - DAY)
    write(tmp_path, "notes/a.md", NOW - DAY)
    write(tmp_path, "notes/b.md", NOW - 40 * DAY)
    chosen = await picker(tmp_path, log, Turns([])).next_document(None, set())
    assert chosen == Path("notes/a.md")


async def test_a_document_read_since_its_change_waits_until_it_changes(tmp_path, log):
    clock = Clock()
    write(tmp_path, "notes/a.md", NOW - DAY)
    documents = picker(tmp_path, log, Turns([]), clock)
    assert await documents.next_document(None, set()) == Path("notes/a.md")
    await log.append(record("notes/a.md", NOW))
    assert await documents.next_document(None, set()) is None
    os.utime(tmp_path / "notes" / "a.md", (NOW + DAY, NOW + DAY))
    clock.now = NOW + REFRESH_S + 1
    assert await documents.next_document(None, set()) == Path("notes/a.md")


async def test_readme_and_pdf_count_as_documents_and_other_files_stay_out(tmp_path, log):
    write(tmp_path, "notes/y.py", NOW)
    write(tmp_path, "notes/x.pdf", NOW - DAY)
    write(tmp_path, "notes/README", NOW - 2 * DAY)
    documents = picker(tmp_path, log, Turns([]))
    assert await documents.next_document(None, set()) == Path("notes/x.pdf")
    assert await documents.next_document(None, {"notes/x.pdf"}) == Path("notes/README")
    assert await documents.next_document(None, {"notes/x.pdf", "notes/README"}) is None


async def test_a_folder_subject_reads_inside_that_folder_wiki_pages_included(tmp_path, log):
    write(tmp_path, "notes/newer.md", NOW)
    write(tmp_path, "Wiki/wiki/concepts/page.md", NOW - DAY)
    write(tmp_path, "Wiki/wiki/sources/older.md", NOW - 2 * DAY)
    chosen = await picker(tmp_path, log, Turns([])).next_document(str(tmp_path / "Wiki"), set())
    assert chosen == Path("Wiki/wiki/concepts/page.md")


async def test_a_folder_outside_the_root_is_read_as_a_topic(tmp_path, log):
    write(tmp_path, "notes/etc.md", NOW - DAY)
    write(tmp_path, "notes/other.md", NOW)
    chosen = await picker(tmp_path, log, Turns([])).next_document("/etc", set())
    assert chosen == Path("notes/etc.md")


async def test_a_topic_ranks_by_the_cosine_with_the_subject(tmp_path, log):
    write(tmp_path, "notes/recent.md", NOW)
    write(tmp_path, "papers/urns.pdf", NOW - 30 * DAY)
    chosen = await picker(tmp_path, log, Turns([])).next_document("urns", set())
    assert chosen == Path("papers/urns.pdf")


async def test_the_owners_talk_steers_undirected_picks(tmp_path, log):
    write(tmp_path, "notes/urns.md", NOW)
    write(tmp_path, "notes/budget.md", NOW)
    said = [("assistant", "Which paper?"), ("user", "the urns from the dig")]
    chosen = await picker(tmp_path, log, Turns(said)).next_document(None, set())
    assert chosen == Path("notes/urns.md")


async def test_excluded_pages_are_passed_over(tmp_path, log):
    write(tmp_path, "notes/newer.md", NOW)
    write(tmp_path, "notes/older.md", NOW - DAY)
    documents = picker(tmp_path, log, Turns([]))
    assert await documents.next_document(None, set()) == Path("notes/newer.md")
    assert await documents.next_document(None, {"notes/newer.md"}) == Path("notes/older.md")


async def test_only_the_owners_documents_are_chosen(tmp_path, log):
    root = tmp_path / "home"
    write(root, "notes/plan.md", NOW)
    write(root, "Papers/urns.pdf", NOW)
    write(root, "jarvis/research/n.md", NOW)
    write(root, "jarvis/data/run/voice.md", NOW)
    write(root, ".claude/projects/t.md", NOW)
    write(root, "Dropbox/Settings/claude/c.md", NOW)
    write(root, "secrets/key.md", NOW)
    (root / ".claude-sync").symlink_to(root / "Dropbox/Settings/claude", target_is_directory=True)
    documents = picker(
        root, log, Turns([]), leave_out=[root / "jarvis"], deny=["**/secrets/**"]
    )
    taken = set()
    for _ in range(10):
        chosen = await documents.next_document(None, taken)
        if chosen is None:
            break
        taken.add(chosen.as_posix())
    assert taken == {"notes/plan.md", "Papers/urns.pdf"}


async def test_a_text_document_above_the_guard_is_left_out(tmp_path, log, monkeypatch):
    monkeypatch.setattr(document_picker, "DOCUMENT_GUARD", 10)
    for page in ("notes/long.md", "Papers/long.pdf"):
        path = tmp_path / page
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 20)
        os.utime(path, (NOW, NOW))
    chosen = await picker(tmp_path, log, Turns([])).next_document(None, set())
    assert chosen == Path("Papers/long.pdf")
