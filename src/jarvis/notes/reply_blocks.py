import re

NOTHING_NEW = "NOTHING NEW"
FILE = re.compile(
    r"^=== (?P<close>close )?(?P<path>\S+)(?: summary: (?P<summary>.+?))?"
    r"(?: instructed: (?P<instructed>.+?))?[ \t]*$",
    re.MULTILINE,
)


class ReplyBlocks:
    """Parses the `=== <path>` blocks of a pass reply."""

    @staticmethod
    def parse(reply: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
        """Returns the files of a pass reply by path, the quoted instruction and each summary.

        Raises:
            ValueError: The reply holds text outside its blocks or no block at all.
        """
        text = reply.strip()
        if text == NOTHING_NEW:
            return {}, {}, {}
        marks = list(FILE.finditer(text))
        if not marks or text[: marks[0].start()].strip():
            raise ValueError(f"Reflector reply is unusable: {len(text)} characters")
        ends = [mark.start() for mark in marks[1:]] + [len(text)]
        files = {
            (mark["close"] or "") + mark["path"]: text[mark.end() : end].strip() + "\n"
            for mark, end in zip(marks, ends, strict=True)
        }
        quotes = {
            mark["path"]: mark["instructed"].strip().strip('"')
            for mark in marks
            if mark["instructed"]
        }
        return (
            files,
            quotes,
            {mark["path"]: mark["summary"].strip() for mark in marks if mark["summary"]},
        )
