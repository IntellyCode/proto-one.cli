import re

from loguru import logger

MARK = re.compile(r"^--- (replace|append|delete|section)(?: (## .+?))?[ \t]*$", re.MULTILINE)
SPLIT = re.compile(r"^\+\+\+[ \t]*$", re.MULTILINE)
HEADING = re.compile(r"^## ", re.MULTILINE)
EMPTY = "none"


class MemoryEdits:
    """The edit operations of a memory pass reply, parsed from one file block and applied once.

    A block of edits is a run of operations, each opened by a marker line:

    - `--- replace`: the exact old text, a line `+++`, then the new text.
    - `--- append ## <Heading>`: the text added to the end of that section.
    - `--- delete`: the exact text removed.
    - `--- section ## <Heading>`: the whole new section, heading line first, replacing the section.

    `replace` and `delete` need their text to occur exactly once, and `append` and `section` need
    their heading to occur exactly once. Each operation logs one DEBUG line with its file, kind,
    section and character count, and an operation that fails its condition logs its skip the same
    way; the others apply in order.
    """

    @staticmethod
    def holds(block: str) -> bool:
        """Returns whether `block` opens with an edit operation."""
        return MARK.match(block.lstrip()) is not None

    @staticmethod
    def apply(text: str, block: str, path: str) -> str:
        """Returns `text` with the operations of `block` applied in order.

        Args:
            text: The current text of the file.
            block: The reply block of operations.
            path: The file's path, named in the skip lines.
        """
        marks = list(MARK.finditer(block))
        ends = [mark.start() for mark in marks[1:]] + [len(block)]
        for mark, end in zip(marks, ends, strict=True):
            body = block[mark.end() : end].strip("\n")
            result = _apply(text, mark[1], mark[2], body)
            section = mark[2] or "-"
            if result is None:
                logger.debug(
                    "Memory edit skipped: path={} kind={} section={!r} chars={}",
                    path,
                    mark[1],
                    section,
                    len(body),
                )
            else:
                logger.debug(
                    "Memory edit applied: path={} kind={} section={!r} chars={}",
                    path,
                    mark[1],
                    section,
                    len(body),
                )
                text = result
        return text


def _apply(text: str, kind: str, heading: str | None, body: str) -> str | None:
    if kind == "replace":
        old, found, new = _split(body)
        return _once(text, old, new) if found else None
    if kind == "delete":
        return _once(text, body + "\n", "") if body + "\n" in text else _once(text, body, "")
    span = _section(text, heading)
    if span is None:
        return None
    start, end = span
    current = text[start:end]
    if kind == "section":
        new = body if body.startswith(f"{heading}\n") or body == heading else f"{heading}\n{body}"
        return text[:start] + _closed(new, end < len(text)) + text[end:]
    lines = current.rstrip("\n").split("\n")
    kept = lines[:-1] if lines[1:] and lines[-1].strip() == EMPTY else lines
    return text[:start] + _closed("\n".join([*kept, body]), end < len(text)) + text[end:]


def _split(body: str) -> tuple[str, bool, str]:
    mark = SPLIT.search(body)
    if mark is None:
        return body, False, ""
    return body[: mark.start()].strip("\n"), True, body[mark.end() :].strip("\n")


def _once(text: str, old: str, new: str) -> str | None:
    return text.replace(old, new) if old and text.count(old) == 1 else None


def _section(text: str, heading: str | None) -> tuple[int, int] | None:
    if heading is None:
        return None
    marks = list(re.finditer(rf"^{re.escape(heading)}[ \t]*$", text, re.MULTILINE))
    if len(marks) != 1:
        return None
    following = HEADING.search(text, marks[0].end())
    return marks[0].start(), following.start() if following else len(text)


def _closed(section: str, more: bool) -> str:
    return section.rstrip("\n") + ("\n\n" if more else "\n")
