from pathlib import Path
from types import SimpleNamespace

from jarvis.contracts import FileEntry, FoundFiles
from jarvis.heartbeat.steer import Steer
from jarvis.heartbeat.steer_picker import SteerPicker
from jarvis.heartbeat.steer_read import SteerRead

NOW = 1_800_000_000.0


def entry(path: str, kind: str = "file") -> FileEntry:
    """Returns an entry of `path` with `kind`."""
    return FileEntry(path=path, kind=kind, size=None if kind == "folder" else 0, modified=NOW)


def found(*entries: FileEntry) -> FoundFiles:
    """Returns a result holding `entries` in order."""
    return FoundFiles(entries=list(entries), total=len(entries), status="complete")


class Documents:
    """`DocumentPicker` stand-in with a scripted folder pick and refused paths."""

    def __init__(
        self,
        root: Path,
        answers: list[Path | None] | None = None,
        refused: set[str] | None = None,
    ):
        self._root = root
        self._answers = list(answers or [])
        self._refused = refused or set()
        self.folders: list[Path] = []

    async def folder_of(self, subject: str) -> Path | None:
        """Returns `subject` as a folder when it starts with a slash."""
        return Path(subject) if subject.startswith("/") else None

    async def next_document(self, folder: Path, exclude: set[str]) -> Path | None:
        """Returns the next scripted page for `folder`."""
        self.folders.append(folder)
        return self._answers.pop(0) if self._answers else None

    async def admitted(self, paths: list[str], exclude: set[str]) -> list[str]:
        """Returns the root-relative paths, once each, outside `exclude` and the refused ones."""
        kept: list[str] = []
        taken: set[str] = set()
        for path in paths:
            page = (
                Path(path).relative_to(self._root).as_posix()
                if Path(path).is_absolute()
                else path
            )
            if page in exclude or page in self._refused or page in taken:
                continue
            taken.add(page)
            kept.append(page)
        return kept


class Search:
    """`FileSearch` stand-in with scripted hits per search."""

    def __init__(self, found: dict[str, FoundFiles] | None = None):
        self._found = found or {}
        self.queries: list[str] = []

    async def find(
        self, words: str, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Records `words` and returns its scripted hits."""
        self.queries.append(words)
        return self._found.get(words, FoundFiles(entries=[], total=0, status="complete"))


class Reader:
    """`WikiReader` stand-in with scripted links."""

    def __init__(self, links: dict[str, list[str]] | None = None):
        self._links = links or {}

    def read(self, page: str) -> SimpleNamespace:
        """Returns the page's links."""
        return SimpleNamespace(links=list(self._links.get(page, [])))


def make_read(page: str, on_subject: bool = True, cues: list[str] | None = None) -> SteerRead:
    """Returns a read of `page` with the given verdict and cues."""
    return SteerRead(page=page, ts=NOW, on_subject=on_subject, cues=cues or [], gist=None)


def make_steer(subject: str, reads: list[SteerRead] | None = None) -> Steer:
    """Returns a fresh steer on `subject` with `reads`."""
    return Steer(
        intention_id="I-1",
        subject=subject,
        created_ts=NOW,
        weight=1.0,
        reads=reads or [],
        total_reads=0,
        on_idea_reads=0,
    )


class Books:
    """`BookChapters` stand-in that offers `book:B1#0` for a subject and records its calls."""

    def __init__(self):
        self.calls: list[tuple[set[str], int, str]] = []

    async def candidates(self, exclude: set[str], limit: int, subject: str = "") -> list:
        """Records the call and returns one pick."""
        self.calls.append((exclude, limit, subject))
        return [SimpleNamespace(id="book:B1#0")]


def make_picker(
    documents: Documents,
    search: Search,
    reader: Reader,
    wikis: tuple[str, ...] = (),
    books: Books | None = None,
) -> SteerPicker:
    """Returns a `SteerPicker` over the stand-ins."""
    return SteerPicker(documents, search, reader, lambda: list(wikis), books)


async def test_a_topic_steer_picks_the_first_admitted_file_in_the_search_order(tmp_path):
    subject = "urn models"
    search = Search({subject: found(entry("books/physics.pdf"), entry("notes/a.md"))})
    picker = make_picker(Documents(tmp_path), search, Reader())
    assert await picker.next_page(make_steer(subject), set()) == Path("books/physics.pdf")
    assert search.queries == [subject]


async def test_read_files_lead_to_the_next_search(tmp_path):
    subject = "urn models"
    read = make_read("notes/read.md", cues=["robust control", "model doubt"])
    search = Search(
        {
            subject: found(entry("notes/a.md")),
            "robust control OR model doubt": found(entry("notes/b.md")),
        }
    )
    documents = Documents(tmp_path, refused={"notes/a.md"})
    picker = make_picker(documents, search, Reader())
    assert await picker.next_page(make_steer(subject, [read]), set()) == Path("notes/b.md")
    assert search.queries == [subject, "robust control OR model doubt"]


async def test_only_the_newest_three_on_idea_reads_drive_searches_newest_first(tmp_path):
    subject = "urn models"
    reads = [
        make_read(f"notes/read{index}.md", cues=[f"c{index}a", f"c{index}b"])
        for index in range(1, 6)
    ]
    search = Search()
    picker = make_picker(Documents(tmp_path), search, Reader())
    await picker.next_page(make_steer(subject, reads), set())
    assert search.queries == [subject, "c5a OR c5b", "c4a OR c4b", "c3a OR c3b"]


async def test_links_follow_the_searches(tmp_path):
    subject = "urn models"
    read = make_read("W/wiki/sources/a.md")
    reader = Reader({"W/wiki/sources/a.md": ["b"]})
    documents = Documents(tmp_path)
    picker = make_picker(documents, Search(), reader, wikis=("W",))
    assert await picker.next_page(make_steer(subject, [read]), set()) == Path(
        "W/wiki/concepts/b.md"
    )


async def test_a_folder_steer_reads_its_folder_first(tmp_path):
    search = Search()
    documents = Documents(tmp_path, answers=[Path("folder/a.md")])
    picker = make_picker(documents, search, Reader())
    assert await picker.next_page(make_steer("/x/folder"), set()) == Path("folder/a.md")
    assert documents.folders == [Path("/x/folder")]
    assert search.queries == []


async def test_a_topic_steer_without_a_file_hit_picks_a_book_chapter(tmp_path):
    books = Books()
    picker = make_picker(Documents(tmp_path), Search(), Reader(), books=books)
    assert await picker.next_page(make_steer("rules"), {"x"}) == Path("book:B1#0")
    assert books.calls == [({"x"}, 1, "rules")]


async def test_a_folder_steer_offers_no_book(tmp_path):
    books = Books()
    picker = make_picker(Documents(tmp_path), Search(), Reader(), books=books)
    assert await picker.next_page(make_steer("/folder"), set()) is None
    assert books.calls == []
