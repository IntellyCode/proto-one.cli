import re
from typing import get_args

from jarvis.contracts import HumourType, Reply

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
HUMOUR_TAG = re.compile(r"⟨h:\s*(\w+)\s*⟩")
HUMOUR_TYPES = frozenset(get_args(HumourType))


class ReplyReader:
    """The one reader of a voice or mind reply.

    It reads in this order: a reply holding `<|nothing|>` anywhere returns a `nothing` reply and
    the whole reply stays unsaid; markdown
    leaves the text, a link keeping its words, paired emphasis stars leave their words, and a
    lone `*` stays; humour tags `⟨h: type⟩` leave the text and give
    their known `HumourType`s; whitespace collapses and a sentence wrapped in one pair of quotes
    loses that pair; as the last step, text that ends without closing punctuation gains a full
    stop.
    """

    def strip(self, reply: str) -> str:
        """Returns `reply` without markdown, emphasis stars, humour tags and the nothing token."""
        return HUMOUR_TAG.sub("", self._unmarked(reply.replace(NOTHING, "")))

    @staticmethod
    def _unmarked(reply: str) -> str:
        text = MARKDOWN.sub(lambda match: match["link"] or "", reply)
        return EMPHASIS.sub(lambda match: match["text"], text)

    def read(self, reply: str) -> Reply:
        """Returns `reply` as spoken text and its humour types."""
        if NOTHING in reply:
            return Reply(text="", humour=[], nothing=True)
        text = self.strip(reply)
        tags = HUMOUR_TAG.findall(self._unmarked(reply))
        humour = [kind for kind in tags if kind in HUMOUR_TYPES]
        text = " ".join(text.split())
        if len(text) > 1 and text[0] in OPENING_QUOTES and text[-1] in CLOSING_QUOTES:
            text = text[1:-1].strip()
        if text:
            last = text[-1]
            if last in CLOSING_QUOTES and len(text) > 1:
                last = text[-2]
            if last not in CLOSING:
                text += "."
        return Reply(text=text, humour=humour, nothing=False)
