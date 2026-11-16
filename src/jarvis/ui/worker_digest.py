from collections import deque
from pathlib import PurePosixPath
from urllib.parse import urlparse

from jarvis.contracts import WorkerStream
from jarvis.ui.feed_row import FeedRow

DIGEST_STEPS = 3
FILE_VERBS = {"Read": "reading", "Edit": "editing", "Write": "writing"}


class WorkerDigest:
    """The readable sentence a worker row shows: what the worker is doing now.

    `add` takes the task's stream entries in order. `text` returns the worker's latest text, read
    as the worker view's `FeedRow` reads it, followed by the latest `DIGEST_STEPS` calls made
    since that text, each as a phrase such as `reading budget.md`; while a question put through
    `think` waits for the worker's next message, the sentence is that question. Before any entry
    the sentence is empty.
    """

    def __init__(self) -> None:
        self._text = ""
        self._steps: deque[str] = deque(maxlen=DIGEST_STEPS)
        self._question: str | None = None

    def add(self, entry: WorkerStream) -> None:
        """Takes one entry of the task's stream; a sub-agent's entry leaves the sentence as is."""
        if entry.agent is not None:
            return
        match entry.kind:
            case "text":
                row = FeedRow.of(entry)
                self._text = row.text if row else ""
                self._steps.clear()
            case "call":
                self._steps.append(_phrase(entry.text))
            case "question":
                self._question = entry.text
            case "prompt":
                self._question = None

    def text(self) -> str:
        """Returns the sentence."""
        if self._question is not None:
            return f"Waiting for an answer: {' '.join(self._question.split())}"
        text = " ".join(self._text.split())
        if not self._steps:
            return text
        steps = ", then ".join(self._steps) + "."
        return f"{text} Now {steps}" if text else steps[0].upper() + steps[1:]


def _phrase(step: str) -> str:
    """Returns the plain phrase for a worker's step line."""
    tool, _, rest = step.partition(" ")
    if tool in FILE_VERBS:
        return f"{FILE_VERBS[tool]} {PurePosixPath(rest).name}"
    match tool:
        case "Bash":
            return "running a command"
        case "Grep":
            pattern = rest.rsplit(" in ", 1)[0]
            return f"searching for {pattern}" if pattern.replace(" ", "").isalnum() else (
                "searching the files")
        case "Glob":
            return "listing files"
        case "WebFetch":
            return f"opening {urlparse(rest).netloc or rest}"
        case "WebSearch":
            return f"searching the web for {rest}"
    return f"using {tool.rsplit('__', 1)[-1].replace('_', ' ')}"
