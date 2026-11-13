from collections import deque

from jarvis.contracts import WorkerStream

DIGEST_CHARS = 280
DIGEST_STEPS = 3


class WorkerDigest:
    """The short paragraph a worker row shows: what the worker is doing now.

    `add` takes the task's stream entries in order. `text` returns the end of the worker's
    latest text, up to `DIGEST_CHARS` characters from a word start, then the step lines of the
    latest `DIGEST_STEPS` calls made since that text; while a question put through `think`
    waits for the worker's next message, the paragraph is that question. Before any entry
    the paragraph is empty.
    """

    def __init__(self) -> None:
        self._text = ""
        self._steps: deque[str] = deque(maxlen=DIGEST_STEPS)
        self._question: str | None = None

    def add(self, entry: WorkerStream) -> None:
        """Takes one entry of the task's stream."""
        match entry.kind:
            case "text":
                self._text = entry.text
                self._steps.clear()
            case "call":
                self._steps.append(entry.text)
            case "question":
                self._question = entry.text
            case "prompt":
                self._question = None

    def text(self) -> str:
        """Returns the paragraph."""
        if self._question is not None:
            return f"Waits on an answer: {self._question}"
        return " · ".join(filter(None, [_tail(self._text), " → ".join(self._steps)]))


def _tail(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) <= DIGEST_CHARS:
        return flat
    cut = flat[-DIGEST_CHARS:]
    return "…" + cut[cut.find(" ") + 1:]
