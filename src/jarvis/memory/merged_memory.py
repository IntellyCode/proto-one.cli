from pathlib import Path

from jarvis.memory.memory_folder import PREFERENCES, RECENT, MemoryFolder

OPENING = "The owner's lines refine these defaults and decide wherever they differ."


class MergedMemory:
    """The owner's memory file with the default standing preferences merged into its preferences.

    `text()` returns `MEMORY.md` of `folder`, its `## Standing preferences` section opening with
    `OPENING`, then each line of the defaults file at `defaults_path` followed directly by the
    owner's lines of the same scope, then the owner's lines whose scope no default holds. A line's
    scope is the text before its first `: `, compared case-folded. The defaults file is read on
    each call. With no default line the memory text is returned as it is; with an empty memory
    file the result is the section alone.
    """

    def __init__(self, folder: MemoryFolder, defaults_path: Path):
        self._folder = folder
        self._defaults_path = defaults_path

    def text(self) -> str:
        """Returns the memory file with the default preferences merged into its preferences."""
        memory = self._folder.memory().strip()
        defaults = self._defaults()
        if not defaults:
            return memory
        lines = memory.splitlines()
        start = lines.index(PREFERENCES) if PREFERENCES in lines else None
        end = len(lines)
        owner: list[str] = []
        if start is not None:
            end = next(
                (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
                len(lines),
            )
            owner = [line for line in lines[start + 1 : end] if line.startswith("- ")]
        section = [PREFERENCES, OPENING, *_refined(defaults, owner)]
        if start is None:
            at = lines.index(RECENT) if RECENT in lines else len(lines)
            lines[at:at] = [*section, ""]
        else:
            body_end = end
            while body_end > start + 1 and not lines[body_end - 1].strip():
                body_end -= 1
            lines[start:body_end] = section
        return "\n".join(lines).strip()

    def _defaults(self) -> list[str]:
        if not self._defaults_path.is_file():
            return []
        lines = self._defaults_path.read_text().splitlines()
        return [line for line in lines if line.startswith("- ")]


def _refined(defaults: list[str], owner: list[str]) -> list[str]:
    """Returns each default with the owner's lines of its scope after it, then the other lines."""
    scopes = {_scope(line) for line in defaults}
    lines: list[str] = []
    for default in defaults:
        lines.append(default)
        lines += [line for line in owner if _scope(line) == _scope(default)]
    lines += [line for line in owner if _scope(line) not in scopes]
    return lines


def _scope(line: str) -> str:
    return line[2:].split(": ", 1)[0].casefold()
