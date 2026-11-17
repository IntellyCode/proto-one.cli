from pathlib import Path
from typing import Any


class PdfBook:
    """A PDF at `path`, read through PDFKit from the `quartz` module.

    `contents()` returns the page count and the outline as `(label, page)`, pages counted from
    1, depth first. `pages(first, last)` returns the text of pages `first` to `last`, each under
    a `[page n]` line; `last` stops at the final page. A file PDFKit cannot open raises
    `ValueError`.
    """

    def __init__(self, path: Path, quartz: Any):
        self._document = quartz.PDFDocument.alloc().initWithURL_(
            quartz.NSURL.fileURLWithPath_(str(path))
        )
        if self._document is None:
            raise ValueError(f"PDFKit cannot open {path.name}.")

    def contents(self) -> tuple[int, list[tuple[str, int | None]]]:
        """Returns the page count and the outline."""
        root = self._document.outlineRoot()
        return self._document.pageCount(), [] if root is None else self._outline(root)

    def pages(self, first: int, last: int) -> str:
        """Returns the text of pages `first` to `last`, counted from 1."""
        count = self._document.pageCount()
        if not 1 <= first <= count or last < first:
            raise ValueError(f"The PDF's pages run from 1 to {count}.")
        parts = []
        for index in range(first - 1, min(last, count)):
            words = self._document.pageAtIndex_(index).string() or ""
            parts.append(f"[page {index + 1}]\n{words.strip()}")
        return "\n\n".join(parts)

    def _outline(self, node: Any) -> list[tuple[str, int | None]]:
        """Returns the entries under the outline `node`, depth first."""
        entries = []
        for i in range(node.numberOfChildren()):
            child = node.childAtIndex_(i)
            destination = child.destination()
            page = None if destination is None else destination.page()
            number = None if page is None else self._document.indexForPage_(page) + 1
            entries.append((child.label() or "", number))
            entries += self._outline(child)
        return entries
