import re

import unicodeit
from rich.markdown import Markdown

from jarvis.ui.palette import INK
from jarvis.ui.terminal_text import clean

CODE = re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)
DISPLAY = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
INLINE = re.compile(r"(?<![\\$])\$(?=\S)([^$\n]*?\S)\$(?!\d)")
FRAC = re.compile(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
SQRT = re.compile(r"\\sqrt\s*\{([^{}]*)\}")
INDENT = "\u00a0" * 4
HEADING = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)


def _group(term: str) -> str:
    term = term.strip()
    return term if re.fullmatch(r"\\[A-Za-z]+|[A-Za-z]|\d+", term) else f"({term})"


def formula(source: str) -> str:
    """Returns the LaTeX `source` of one formula as Unicode text."""
    previous = None
    while previous != source:
        previous = source
        source = FRAC.sub(lambda m: f"{_group(m[1])}/{_group(m[2])}", source)
        source = SQRT.sub(lambda m: f"√{_group(m[1])}", source)
    text = unicodeit.replace(source.strip())
    return re.sub(r"[{}]", "", text)


def latex_to_unicode(text: str) -> str:
    """Returns `text` with its LaTeX formulas as Unicode.

    Each `$...$` formula reads inline, each `$$...$$` formula sits on its own indented line, and
    code spans and code blocks stay as written.
    """
    parts = CODE.split(text)
    for index in range(0, len(parts), 2):
        piece = DISPLAY.sub(lambda m: f"\n\n{INDENT}{formula(m[1])}\n\n", parts[index])
        parts[index] = INLINE.sub(lambda m: formula(m[1]), piece)
    return "".join(parts)


class MarkdownWords(Markdown):
    """The markdown rendering of `source` with its LaTeX formulas as Unicode.

    `plain` is the converted markup; a heading draws as a bold line.
    """

    def __init__(self, source: str) -> None:
        self.plain = HEADING.sub(r"**\1**", latex_to_unicode(clean(source)))
        super().__init__(self.plain, style=INK)
