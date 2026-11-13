import hashlib
import os
from pathlib import Path, PurePosixPath

from jarvis.contracts.records.wiki_page import WikiPage
from jarvis.wiki import front_matter


class WikiReader:
    """Read-only access to the page files of the configured wiki sections.

    Every read resolves the page's real path, requires it inside a section's real path and opens
    the file with mode `"r"`. The methods block on file I/O and run on the default executor.
    """

    def __init__(self, wiki_dir: Path, sections: list[str]) -> None:
        self._wiki_dir = wiki_dir
        self._sections = sections

    def pages(self) -> list[str]:
        """Returns the paths, relative to the wiki root, of every `*.md` file under the sections.

        Files inside hidden directories are skipped.
        """
        pages = []
        for section in self._sections:
            for path in sorted((self._wiki_dir / section).rglob("*.md")):
                relative = path.relative_to(self._wiki_dir)
                if not any(part.startswith(".") for part in relative.parts[:-1]):
                    pages.append(relative.as_posix())
        return pages

    def read(self, path: str) -> WikiPage:
        """Reads one page with its front matter, links and digest.

        Args:
            path: The page path relative to the wiki root.

        Returns:
            The page; `level` is `concept` under `*/wiki/concepts/`, `source` under
            `*/wiki/sources/`, and `other` elsewhere.

        Raises:
            ValueError: The path resolves outside every section.
        """
        section, text = self._open(path)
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
            sha256=_sha256(text),
            text=body,
        )

    def digest(self, path: str) -> str:
        """Returns the SHA-256 hex digest of the page file's bytes.

        Raises:
            ValueError: The path resolves outside every section.
        """
        return _sha256(self._open(path)[1])

    def _open(self, path: str) -> tuple[str, str]:
        real = os.path.realpath(self._wiki_dir / path)
        for section in self._sections:
            root = os.path.realpath(self._wiki_dir / section)
            if os.path.commonpath([real, root]) == root:
                with open(real, encoding="utf-8", newline="") as file:
                    return section, file.read()
        raise ValueError(f"{path} lies outside the wiki sections")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
