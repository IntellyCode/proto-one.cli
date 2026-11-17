import html
import posixpath
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from jarvis.mac.html_text import HtmlText

CONTAINER = "META-INF/container.xml"
FAIRPLAY = "META-INF/sinf.xml"
NCX = "application/x-dtbncx+xml"
ENTITY = re.compile(r"&([A-Za-z][A-Za-z0-9]*);")
XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}


class EpubBook:
    """An EPUB package at `path`, as Books keeps it in a folder or as a zip file.

    `contents()` returns `(n, title)` for each item of the reading order, `n` counted from 0 as
    Books' highlights count it, the title taken from the navigation document, else the NCX, else
    the file's name. `chapter(n)` returns item `n` as plain text, one line per paragraph.
    `store_bought()` holds when the package carries FairPlay's `sinf.xml`. A malformed package
    file, or a reference that leads outside the book, raises `ValueError` naming it.
    """

    def __init__(self, path: Path):
        self._path = path
        if self.store_bought():
            self._spine, self._titles = [], {}
            return
        rootfile = self._xml(CONTAINER).find(".//{*}rootfile").get("full-path")
        package = self._xml(rootfile)
        base = posixpath.dirname(rootfile)
        manifest = {
            item.get("id"): item for item in package.iterfind(".//{*}manifest/{*}item")
        }
        spine = package.find(".//{*}spine")
        self._spine = [
            _join(base, manifest[ref.get("idref")].get("href"))
            for ref in spine.iterfind("{*}itemref")
            if ref.get("idref") in manifest
        ]
        nav = next(
            (item for item in manifest.values() if "nav" in (item.get("properties") or "").split()),
            None,
        )
        ncx = manifest.get(spine.get("toc"))
        if ncx is None:
            ncx = next((item for item in manifest.values() if item.get("media-type") == NCX), None)
        self._titles = {}
        if nav is not None:
            self._titles = self._nav_titles(_join(base, nav.get("href")))
        elif ncx is not None:
            self._titles = self._ncx_titles(_join(base, ncx.get("href")))

    def contents(self) -> list[tuple[int, str]]:
        """Returns `(n, title)` for each item of the reading order."""
        return [
            (n, self._titles.get(name) or posixpath.splitext(posixpath.basename(name))[0])
            for n, name in enumerate(self._spine)
        ]

    def chapter(self, n: int) -> str:
        """Returns item `n` of the reading order as plain text."""
        if not 0 <= n < len(self._spine):
            raise ValueError(f"The book's chapters run from 0 to {len(self._spine) - 1}.")
        markup = self._read(self._spine[n]).decode("utf-8-sig", errors="replace")
        return HtmlText().text(markup)

    def store_bought(self) -> bool:
        """Returns whether the package carries FairPlay's `sinf.xml`."""
        if self._path.is_dir():
            return (self._path / FAIRPLAY).exists()
        with zipfile.ZipFile(self._path) as archive:
            return FAIRPLAY in archive.namelist()

    def _nav_titles(self, name: str) -> dict[str, str]:
        """Returns the title of each file the navigation document links, first link first."""
        titles: dict[str, str] = {}
        for link in self._xml(name).iterfind(".//{*}a"):
            target = _join(posixpath.dirname(name), (link.get("href") or "").split("#")[0])
            titles.setdefault(target, " ".join("".join(link.itertext()).split()))
        return titles

    def _ncx_titles(self, name: str) -> dict[str, str]:
        """Returns the title of each file the NCX points to, first point first."""
        titles: dict[str, str] = {}
        for point in self._xml(name).iterfind(".//{*}navPoint"):
            label = point.find("{*}navLabel/{*}text")
            content = point.find("{*}content")
            if label is None or content is None:
                continue
            target = _join(posixpath.dirname(name), (content.get("src") or "").split("#")[0])
            titles.setdefault(target, " ".join((label.text or "").split()))
        return titles

    def _xml(self, name: str) -> ElementTree.Element:
        """Returns the parsed XML of the package file `name`, HTML entities resolved."""
        source = ENTITY.sub(_resolve, self._read(name).decode("utf-8-sig"))
        try:
            return ElementTree.fromstring(source)
        except ElementTree.ParseError as error:
            raise ValueError(f"The book's file {name} is malformed: {error}.") from error

    def _read(self, name: str) -> bytes:
        """Returns the bytes of the package file `name`, which lies inside the book."""
        if name == ".." or name.startswith(("../", "/")):
            raise ValueError(f"The book's file {name} lies outside the book.")
        if self._path.is_dir():
            file = (self._path / name).resolve()
            if not file.is_relative_to(self._path.resolve()):
                raise ValueError(f"The book's file {name} lies outside the book.")
            return file.read_bytes()
        with zipfile.ZipFile(self._path) as archive:
            return archive.read(name)


def _join(base: str, href: str) -> str:
    """Returns `href` resolved against the package folder `base`."""
    return posixpath.normpath(posixpath.join(base, unquote(href)))


def _resolve(match: re.Match) -> str:
    """Returns an HTML named entity as its character, the five XML entities as written."""
    if match.group(1) in XML_ENTITIES:
        return match.group(0)
    return html.unescape(match.group(0))
