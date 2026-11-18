from jarvis.contracts import FinalTranscript, Heard

type QueuedItem = tuple[FinalTranscript, Heard] | str


class QueuedSpeech:
    """The speech heard while a reply runs, held in arrival order for the next reply.

    `hold_voice` keeps a final transcript with its speaker runs and `hold_text` a typed line;
    every item stays until `take` returns them all, oldest first, and empties the hold, and
    `put_back` returns taken items to its front.
    """

    def __init__(self):
        self._items: list[QueuedItem] = []

    @property
    def pending(self) -> bool:
        """Whether an item waits."""
        return bool(self._items)

    def hold_voice(self, final: FinalTranscript, heard: Heard):
        """Holds the speech of `final`, spoken as the runs of `heard`."""
        self._items.append((final, heard))

    def hold_text(self, text: str):
        """Holds the typed line `text`."""
        self._items.append(text)

    def put_back(self, items: list[QueuedItem]):
        """Returns `items`, taken earlier, to the front of the hold."""
        self._items = [*items, *self._items]

    def take(self) -> list[QueuedItem]:
        """Returns every held item, oldest first, and empties the hold."""
        items, self._items = self._items, []
        return items
