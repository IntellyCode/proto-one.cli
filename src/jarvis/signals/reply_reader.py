import re
from typing import get_args

from jarvis.contracts import HumourType, Reply

NOTHING = "<|nothing|>"
CLOSING = ".!?…"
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
    their known `HumourType`s; whitespace collapses and surrounding quotes leave; as the last
    step, text that ends without closing punctuation gains a full stop.
    """

    def read(self, reply: str) -> Reply:
        """Returns `reply` as spoken text and its humour types."""
        if NOTHING in reply:
            return Reply(text="", humour=[], nothing=True)
        text = MARKDOWN.sub(lambda match: match["link"] or "", reply)
        text = EMPHASIS.sub(lambda match: match["text"], text)
        humour = [kind for kind in HUMOUR_TAG.findall(text) if kind in HUMOUR_TYPES]
        text = " ".join(HUMOUR_TAG.sub("", text).split()).strip("\"“”'")
        if text and text[-1] not in CLOSING:
            text += "."
        return Reply(text=text, humour=humour, nothing=False)
