import hashlib
import os
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from jarvis.contracts.records.wiki_page import WikiPage
from jarvis.wiki import front_matter

READ_GUARD = 10_000_000


class WikiReader:
    """Read-only access to the pages under the root folder.

    `pages()` lists the Markdown pages of the wikis `wikis` returns at each call. `read()` and
    `digest()` take any file whose real path lies inside the root's real path: a page's `section`
    is the wiki folder it lies in, or "" outside every wiki; a PDF reads with empty text and the
    digest of its bytes. Every text file opens with mode `"r"`, a PDF with `"rb"`. The methods
    block on file I/O and run on the default executor.
    """

    def __init__(self, wiki_dir: Path, wikis: Callable[[], list[str]]) -> None:
        self._wiki_dir = wiki_dir
        self._wikis = wikis

    def pages(self) -> list[str]:
        """Returns the paths, relative to the root, of every `*.md` file under the wikis.

        Files inside hidden directories are skipped.
        """
        pages = []
        for wiki in self._wikis():
            for path in sorted((self._wiki_dir / wiki).rglob("*.md")):
                relative = path.relative_to(self._wiki_dir)
                if not any(part.startswith(".") for part in relative.parts[:-1]):
                    pages.append(relative.as_posix())
        return pages

    def read(self, path: str) -> WikiPage:
        """Reads one page with its front matter, links and digest.

        A file contributes its first `READ_GUARD` characters, or bytes for a PDF's digest.

        Args:
            path: The page path relative to the root.

        Returns:
            The page; `level` is `concept` under `*/wiki/concepts/`, `source` under
            `*/wiki/sources/`, and `other` elsewhere.

        Raises:
            ValueError: The path resolves outside the root.
        """
        section, text, digest = self._open(path)
        front, body = front_matter.parse(text)
        relative = PurePosixPath(path)
        if relative.match("*/wiki/concepts/*.md"):
            level = "concept"
        elif relative.match("*/wiki/sources/*.md"):
            level = "source"
        else:
            level = "other"
        return WikiPage(
            path=path,
            section=section,
            level=level,
            title=front.get("title") or front.get("concept") or relative.stem,
            authors=front.get("authors") or [],
            year=front.get("year"),
            tags=front.get("tags") or [],
            links=front_matter.links(text),
            sha256=digest,
            text=body,
        )

    def digest(self, path: str) -> str:
        """Returns the SHA-256 hex digest of the file's bytes.

        Raises:
            ValueError: The path resolves outside the root.
        """
        return self._open(path)[2]

    def _open(self, path: str) -> tuple[str, str, str]:
        real = os.path.realpath(self._wiki_dir / path)
        root = os.path.realpath(self._wiki_dir)
        if os.path.commonpath([real, root]) != root:
            raise ValueError(f"{path} lies outside the folder")
        section = self._wiki_of(real)
        if real.endswith(".pdf"):
            with open(real, "rb") as file:
                data = file.read(READ_GUARD)
            return section, "", hashlib.sha256(data).hexdigest()
        with open(real, encoding="utf-8", errors="replace", newline="") as file:
            text = file.read(READ_GUARD)
        return section, text, _sha256(text)

    def _wiki_of(self, real: str) -> str:
        section = ""
        longest = 0
        for wiki in self._wikis():
            root = os.path.realpath(self._wiki_dir / wiki)
            if os.path.commonpath([real, root]) == root and len(root) > longest:
                section = wiki
                longest = len(root)
        return section


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
