import difflib
from typing import Any

from jarvis.memory.thread_folder import ThreadFolder
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

RECALL_THREAD_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {
            "type": "string",
            "description": (
                "The thread's name: its slug as the thread index lists it, for example "
                "'speak-tool'."
            ),
        },
    },
    "required": ["name"],
}


class ThreadTools:
    """The tool `recall_thread`, which returns one thread of the memory folder whole.

    A name that matches no thread answers with the closest thread names.
    """

    def __init__(self, folder: ThreadFolder) -> None:
        self._folder = folder

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding `recall_thread`."""
        return [
            Tool(
                "recall_thread",
                "Returns one thread of your memory whole, by its name from the thread index: "
                "everything said on that subject, in order, with where it stands.",
                RECALL_THREAD_SCHEMA,
                Act.LOOK,
                self._recall,
                reads=True,
            )
        ]

    async def _recall(self, args: dict[str, Any]) -> dict[str, Any]:
        name = args["name"]
        thread = self._folder.thread(name)
        if thread is not None:
            return text(f"Thread {thread.slug} ({thread.folder}):\n\n{thread.text}")
        names = [item.slug for item in self._folder.threads()]
        close = difflib.get_close_matches(name, names, n=3)
        if close:
            return text(f"No thread {name}. Closest: {', '.join(close)}.")
        return text(f"No thread {name}.")
