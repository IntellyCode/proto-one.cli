import difflib
from typing import Any

from jarvis.notes import Essay, Notes
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

DESCRIPTION = (
    "Returns one thread of your memory whole, by its name from the thread index: "
    "everything said on that subject, in order, with where it stands."
)
ESSAYS_DESCRIPTION = (
    " An essay of yours comes back whole the same way, by its name from your essays, with what "
    "was written into it by hand; a thread and an essay of one name come back together."
)
NAME = "The thread's name: its slug as the thread index lists it, for example 'speak-tool'."
ESSAY_NAME = " An essay's name, as your essays are listed, is given the same way."


class ThreadTools:
    """The tool `recall_thread`, which returns one thread of the notes whole.

    With `essays` on it also returns the essay of that name. A name that matches nothing answers
    with the closest names of threads, and of essays when they are on.

    Args:
        notes: The threads and essays.
        essays: Whether the essays can be recalled.
    """

    def __init__(self, notes: Notes, essays: bool = False) -> None:
        self._notes = notes
        self._essays = essays

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding `recall_thread`."""
        name = {"type": "string", "description": NAME + (ESSAY_NAME if self._essays else "")}
        return [
            Tool(
                "recall_thread",
                DESCRIPTION + (ESSAYS_DESCRIPTION if self._essays else ""),
                {"type": "object", "properties": {"name": name}, "required": ["name"]},
                Act.LOOK,
                self._recall,
                reads=True,
            )
        ]

    async def _recall(self, args: dict[str, Any]) -> dict[str, Any]:
        name = args["name"]
        found = []
        thread = self._notes.thread(name)
        if thread is not None:
            found.append(f"Thread {thread.slug} ({thread.folder}):\n\n{thread.text}")
        if self._essays and (essay := self._notes.essays.find(name)) is not None:
            found.append(_essay(essay))
        if found:
            return text("\n\n".join(found))
        missing = f"No thread{' or essay' if self._essays else ''} {name}."
        names = self._notes.thread_names()
        if self._essays:
            names = list(dict.fromkeys([*names, *self._notes.essays.names()]))
        close = difflib.get_close_matches(name, names, n=3)
        if close:
            return text(f"{missing} Closest: {', '.join(close)}.")
        return text(missing)


def _essay(essay: Essay) -> str:
    """Returns `essay` headed by what it is, followed by what was written into it by hand."""
    head = f"Essay {essay.name} ({essay.folder}, written {essay.written:%Y-%m-%d %H:%M})"
    whole = f"{head}:\n\n{essay.text}"
    if not essay.his_changes:
        return whole
    return (
        f"{whole.rstrip()}\n\nWritten into it by hand since you saved it, as [+ added +] and "
        f"[- removed -]:\n{essay.his_changes}"
    )
