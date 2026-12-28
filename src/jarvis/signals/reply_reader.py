import re

NOTHING = "<|nothing|>"
CLOSING = ".!?…"
OPENING_QUOTES = "\"“'‘"
CLOSING_QUOTES = "\"”'’"
MARKDOWN = re.compile(
    r"\[(?P<link>[^\]]*)\]\([^)]*\)|_{2,}|`+|^[ \t]*#+[ \t]*|^[ \t]*[-+*][ \t]+", re.MULTILINE
)
EMPHASIS = re.compile(
    r"(?<![\w*])(?P<stars>\*{1,3})(?=[^\s*])(?P<text>.+?)(?<=[^\s*])(?P=stars)(?![\w*])"
)
HUMOUR_TAG = re.compile(r"⟨h:\s*\w+\s*⟩")


class ReplyReader:
    """The one reader of System 1's sentences.

    A sentence holding `<|nothing|>` stays unsaid. Markdown, paired emphasis stars and `⟨h:…⟩`
    tags leave the text, a link keeping its words.
    """

    def strip(self, reply: str) -> str:
        """Returns `reply` as written: without markup, tags and the nothing token."""
        text = MARKDOWN.sub(lambda match: match["link"] or "", reply.replace(NOTHING, ""))
        return HUMOUR_TAG.sub("", EMPHASIS.sub(lambda match: match["text"], text))

    def read(self, reply: str) -> str:
        """Returns `reply` as spoken, empty for a sentence that stays unsaid.

        Whitespace collapses, one pair of quotes around the whole leaves, and text that ends open
        gains a full stop.
        """
        if NOTHING in reply:
            return ""
        text = " ".join(self.strip(reply).split())
        if len(text) > 1 and text[0] in OPENING_QUOTES and text[-1] in CLOSING_QUOTES:
            text = text[1:-1].strip()
        if text:
            last = text[-1]
            if last in CLOSING_QUOTES and len(text) > 1:
                last = text[-2]
            if last not in CLOSING:
                text += "."
        return text
