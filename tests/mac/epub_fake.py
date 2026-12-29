"""A small EPUB book on disk."""

from pathlib import Path

CONTAINER = (
    '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="content.opf"/></rootfiles></container>'
)
OPF = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf"><manifest>
<item id="nav" href="nav.xhtml" properties="nav"/><item id="c1" href="one.xhtml"/>
</manifest><spine><itemref idref="c1"/></spine></package>"""
NAV = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><a href="one.xhtml">Rule 8</a></nav>'
    "</body></html>"
)
CHAPTER = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{}</p></body></html>'


def write_epub(path: Path) -> Path:
    """Writes a one-chapter EPUB folder whose chapter holds 100 characters."""
    for name, body in {
        "META-INF/container.xml": CONTAINER,
        "content.opf": OPF,
        "nav.xhtml": NAV,
        "one.xhtml": CHAPTER.format("x" * 100),
    }.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(body)
    return path
