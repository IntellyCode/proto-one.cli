from html.parser import HTMLParser

BLOCKS = {
    "p",
    "div",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "tr",
    "blockquote",
    "section",
    "article",
    "pre",
    "dt",
    "dd",
    "figcaption",
    "hr",
    "table",
}
HIDDEN = {"script", "style", "head"}


class HtmlText(HTMLParser):
    """Collects the visible text of an HTML or XHTML document.

    `text(markup)` returns the document's text, one line per paragraph or other block, spaces
    collapsed, with the head, scripts and styles left out and entities resolved.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._hidden = 0

    def text(self, markup: str) -> str:
        """Returns the visible text of `markup`, one line per block."""
        self._parts, self._hidden = [], 0
        self.feed(markup)
        self.close()
        lines = (" ".join(line.split()) for line in "".join(self._parts).split("\n"))
        return "\n".join(line for line in lines if line)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        """Opens a hidden part or starts a block."""
        if tag in HIDDEN:
            self._hidden += 1
        elif tag in BLOCKS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str):
        """Closes a hidden part or ends a block."""
        if tag in HIDDEN:
            self._hidden = max(self._hidden - 1, 0)
        elif tag in BLOCKS:
            self._parts.append("\n")

    def handle_data(self, data: str):
        """Keeps visible text, its line breaks as spaces."""
        if not self._hidden:
            self._parts.append(data.replace("\n", " "))
