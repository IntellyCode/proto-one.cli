import zipfile
from pathlib import Path

import pytest

from jarvis.mac.books.epub_book import EpubBook

CONTAINER = (
    '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>'
)
OPF = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
<manifest>
{nav}<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="c1" href="text/one.xhtml" media-type="application/xhtml+xml"/>
<item id="c2" href="text/two.xhtml" media-type="application/xhtml+xml"/>
<item id="c3" href="text/three.xhtml" media-type="application/xhtml+xml"/>
</manifest>
<spine toc="ncx"><itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/></spine>
</package>"""
NAV_ITEM = '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>\n'
NAV = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>
<nav epub:type="toc"><ol>
<li><a href="text/one.xhtml">Overture</a></li>
<li><a href="text/two.xhtml#start">Rule <b>8</b></a></li>
</ol></nav></body></html>"""
NCX = """<?xml version="1.0"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>
<navPoint id="p1"><navLabel><text>First</text></navLabel><content src="text/one.xhtml"/></navPoint>
<navPoint id="p2"><navLabel><text>Second</text></navLabel><content src="text/two.xhtml"/></navPoint>
</navMap></ncx>"""
CHAPTER = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Hidden</title><style>p{}</style></head>
<body><h1>Rule&nbsp;8</h1><p>Tell   the
truth.</p><p>Second <i>paragraph</i>.</p></body></html>"""


def files(nav: bool) -> dict[str, str]:
    """Returns the files of a three-chapter EPUB, with a navigation document or the NCX alone."""
    return {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": CONTAINER,
        "OEBPS/content.opf": OPF.format(nav=NAV_ITEM if nav else ""),
        "OEBPS/nav.xhtml": NAV,
        "OEBPS/toc.ncx": NCX,
        "OEBPS/text/one.xhtml": CHAPTER,
        "OEBPS/text/two.xhtml": CHAPTER,
        "OEBPS/text/three.xhtml": CHAPTER,
    }


def write_folder(path: Path, contents: dict[str, str]) -> Path:
    """Writes `contents` as an expanded EPUB package at `path`."""
    for name, body in contents.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(body)
    return path


def test_a_folder_package_lists_nav_titles_and_reads_a_chapter_as_text(tmp_path: Path):
    book = EpubBook(write_folder(tmp_path / "Book.epub", files(nav=True)))
    assert book.contents() == [(0, "Overture"), (1, "Rule 8"), (2, "three")]
    assert book.chapter(1) == "Rule 8\nTell the truth.\nSecond paragraph."
    assert book.store_bought() is False


def test_a_zip_package_takes_its_titles_from_the_ncx(tmp_path: Path):
    path = tmp_path / "Book.epub"
    with zipfile.ZipFile(path, "w") as archive:
        for name, body in files(nav=False).items():
            archive.writestr(name, body)
    assert EpubBook(path).contents() == [(0, "First"), (1, "Second"), (2, "three")]


def test_sinf_marks_fairplay_and_font_obfuscation_reads_as_free(tmp_path: Path):
    fonts = {**files(nav=True), "META-INF/encryption.xml": "<encryption/>"}
    assert EpubBook(write_folder(tmp_path / "Free.epub", fonts)).store_bought() is False
    fairplay = {**files(nav=True), "META-INF/sinf.xml": "<sinf/>"}
    assert EpubBook(write_folder(tmp_path / "Store.epub", fairplay)).store_bought() is True


def test_a_chapter_with_loose_html_reads(tmp_path: Path):
    contents = {**files(nav=True), "OEBPS/text/one.xhtml": "<html><body><p>one<br>two</p>"}
    assert EpubBook(write_folder(tmp_path / "Book.epub", contents)).chapter(0) == "one\ntwo"


def test_a_spine_reference_outside_the_book_is_refused(tmp_path: Path):
    (tmp_path / "secret.xhtml").write_text("<p>outside the book</p>")
    opf = OPF.format(nav="").replace("text/one.xhtml", "../../secret.xhtml")
    contents = {**files(nav=False), "OEBPS/content.opf": opf}
    book = EpubBook(write_folder(tmp_path / "books" / "Book.epub", contents))
    with pytest.raises(ValueError, match="lies outside the book"):
        book.chapter(0)
