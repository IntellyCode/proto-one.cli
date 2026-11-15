import os
from pathlib import Path

from jarvis.contracts import FileEntry, FoundFiles
from jarvis.heartbeat.document_picker import DocumentPicker
from jarvis.memory.heartbeat_log import HeartbeatLog
from tests.heartbeat.samples import record

NOW = 1_800_000_000.0


def entry(path: str, kind: str = "file", modified: float = NOW) -> FileEntry:
    """Returns an entry of `path` with `kind` and `modified`."""
    return FileEntry(path=path, kind=kind, size=None if kind == "folder" else 0, modified=modified)


def found(*entries: FileEntry) -> FoundFiles:
    """Returns a result holding `entries` in order."""
    return FoundFiles(entries=list(entries), total=len(entries), status="complete")


EMPTY = FoundFiles(entries=[], total=0, status="complete")


class Search:
    """`FileSearch` stand-in with scripted search and listing results."""

    def __init__(
        self,
        found: dict[str, FoundFiles] | None = None,
        listing: FoundFiles | None = None,
    ):
        self._found = found or {}
        self._listing = listing or EMPTY
        self.queries: list[str] = []
        self.listings: list[Path] = []

    async def find(
        self, words: str, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Records `words` and returns its scripted result."""
        self.queries.append(words)
        return self._found.get(words, EMPTY)

    async def listing(self, folder: Path, inside: list[Path] | None = None) -> FoundFiles:
        """Records `folder` and returns the scripted listing."""
        self.listings.append(folder)
        return self._listing

    async def holds(self, path: Path, inside: list[Path] | None = None) -> bool:
        """Returns True."""
        return True


def picker(
    root: Path,
    log: HeartbeatLog,
    search: Search | None = None,
    leave_out: list[Path] | None = None,
    deny: list[str] | None = None,
) -> DocumentPicker:
    return DocumentPicker(
        root,
        search or Search(),
        log,
        leave_out=leave_out or [],
        deny=deny or [],
    )


def write(root: Path, page: str, mtime: float) -> None:
    path = root / page
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {page}\n")
    os.utime(path, (mtime, mtime))


async def test_a_folder_pick_reads_the_listing_files_first(tmp_path, log):
    write(tmp_path, "Wiki/wiki/concepts/page.md", NOW)
    search = Search(
        listing=found(
            entry(str(tmp_path / "Wiki/wiki"), kind="folder"),
            entry(str(tmp_path / "Wiki/wiki/concepts/page.md")),
        )
    )
    chosen = await picker(tmp_path, log, search).next_document(tmp_path / "Wiki", set())
    assert chosen == Path("Wiki/wiki/concepts/page.md")
    assert search.listings == [tmp_path / "Wiki"]


async def test_folder_of_names_a_folder_inside_the_root_alone(tmp_path, log):
    write(tmp_path, "notes/a.md", NOW)
    documents = picker(tmp_path, log)
    assert await documents.folder_of(str(tmp_path / "notes")) == tmp_path / "notes"
    assert await documents.folder_of("/etc") is None
    assert await documents.folder_of("urn models") is None


async def test_admitted_maps_an_absolute_path_under_a_symlinked_root(tmp_path, log):
    real = tmp_path / "real"
    write(real, "notes/a.md", NOW)
    root = tmp_path / "home"
    root.symlink_to(real, target_is_directory=True)
    documents = picker(root, log)
    assert await documents.admitted([str(real / "notes" / "a.md")], set()) == ["notes/a.md"]


async def test_admitted_drops_paths_outside_the_rules(tmp_path, log):
    root = tmp_path / "home"
    write(root, ".hidden/h.md", NOW)
    write(root, "kept/k.md", NOW)
    write(root, "kept/e.md", NOW)
    write(root, "kept/old.md", NOW)
    write(root, "out/o.md", NOW)
    write(root, "secret/s.md", NOW)
    await log.append(record("kept/old.md", NOW))
    paths = [
        str(root / ".hidden/h.md"),
        str(root / "kept/k.md"),
        str(root / "kept/e.md"),
        str(root / "kept/old.md"),
        str(root / "out/o.md"),
        str(root / "secret/s.md"),
        "/etc/hosts",
        "kept/k.md",
    ]
    documents = picker(root, log, leave_out=[root / "out"], deny=["**/secret/**"])
    assert await documents.admitted(paths, {"kept/e.md"}) == ["kept/k.md"]
