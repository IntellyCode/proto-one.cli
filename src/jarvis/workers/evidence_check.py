import asyncio
from pathlib import Path

from jarvis.contracts import Evidence


class EvidenceCheck:
    """Checks each quoted line of a worker's answer against its file.

    A path is read relative to the task's folder when relative; a quote counts as found when its
    whitespace-normalised text occurs in the whitespace-normalised file. URLs are counted as web
    quotes and left unchecked. `check` runs the file reads on a worker thread.
    """

    async def check(self, evidence: list[Evidence], cwd: Path) -> tuple[str | None, list[str]]:
        """Checks every quote and returns the note for the reader and the lines for the misses."""
        if not evidence:
            return None, []
        return await asyncio.to_thread(self._check, evidence, cwd)

    def _check(self, evidence: list[Evidence], cwd: Path) -> tuple[str, list[str]]:
        found = 0
        checked = 0
        web = 0
        misses: list[str] = []
        texts: dict[Path, str] = {}
        unreadable: dict[Path, str] = {}
        for item in evidence:
            if item.path.startswith(("http://", "https://")):
                web += 1
                continue
            checked += 1
            path = Path(item.path)
            target = path if path.is_absolute() else cwd / path
            if target not in texts and target not in unreadable:
                try:
                    texts[target] = _normalised(target.read_text())
                except (OSError, UnicodeDecodeError) as error:
                    unreadable[target] = type(error).__name__
            if target in unreadable:
                misses.append(f"{item.path}: unreadable ({unreadable[target]})")
            elif _normalised(item.quote) in texts[target]:
                found += 1
            else:
                misses.append(
                    f"{item.path}:{item.line}: quote absent from the file: {item.quote}"
                )
        note = f"{found} of {checked} quotes found in their files"
        if web:
            note += f"; {web} web quotes unchecked"
        return note, misses


def _normalised(text: str) -> str:
    return " ".join(text.split())
