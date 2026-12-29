import difflib
from typing import Any

from jarvis.notes import Interpretation, Notes
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

DESCRIPTION = (
    "Returns one thread of your memory whole, by its name from the thread index: "
    "everything said on that subject, in order, with where it stands."
)
INTERPRETATIONS_DESCRIPTION = (
    " An interpretation of yours comes back whole the same way, by its name from your "
    "interpretations; a thread and an interpretation of one name come back together."
)
NAME = "The thread's name: its slug as the thread index lists it, for example 'speak-tool'."
INTERPRETATION_NAME = (
    " An interpretation's name, as your interpretations are listed, is given the same way."
)


class ThreadTools:
    """The tool `recall_thread`, which returns one thread of the notes whole.

    With `interpretations` on it also returns the interpretation of that name. A name that matches
    nothing answers
    with the closest names of threads, and of interpretations when they are on.

    Args:
        notes: The threads and interpretations.
        interpretations: Whether the interpretations can be recalled.
    """

    def __init__(self, notes: Notes, interpretations: bool = False) -> None:
        self._notes = notes
        self._interpretations = interpretations

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding `recall_thread`."""
        name = {
            "type": "string",
            "description": NAME + (INTERPRETATION_NAME if self._interpretations else ""),
        }
        return [
            Tool(
                "recall_thread",
                DESCRIPTION + (INTERPRETATIONS_DESCRIPTION if self._interpretations else ""),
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
        if (
            self._interpretations
            and (interpretation := self._notes.interpretations.find(name)) is not None
        ):
            found.append(_interpretation(interpretation))
        if found:
            return text("\n\n".join(found))
        missing = f"No thread{' or interpretation' if self._interpretations else ''} {name}."
        names = self._notes.thread_names()
        if self._interpretations:
            names = list(dict.fromkeys([*names, *self._notes.interpretations.names()]))
        close = difflib.get_close_matches(name, names, n=3)
        if close:
            return text(f"{missing} Closest: {', '.join(close)}.")
        return text(missing)


def _interpretation(interpretation: Interpretation) -> str:
    """Returns `interpretation` headed by what it is."""
    head = (
        f"Interpretation {interpretation.name} ({interpretation.folder}, "
        f"written {interpretation.written:%Y-%m-%d %H:%M})"
    )
    return f"{head}:\n\n{interpretation.text}"
