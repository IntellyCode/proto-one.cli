import time

from jarvis.bus import EventBus
from jarvis.contracts import ExchangeRecorded


class Exchange:
    """The lines System 1 read, did and said in one generation, published when it ends.

    `context` holds the lines of the turn, `actions` one `[Action]` line per tool call and `said`
    one `[Said aloud]` line per query. `ExchangeRecorded` is published once, when the generation
    has ended, `bind()` has given the conversation and turn it answers, and every held query has
    its heard text. An exchange built with `always` false publishes only when something was said
    or done; `published` reads whether the exchange published.
    """

    def __init__(self, bus: EventBus, *, always: bool):
        self._bus = bus
        self._always = always
        self._where: tuple[str, str] | None = None
        self._ended = False
        self._published = False
        self._published_event = False
        self._held = 0
        self.context: list[str] = []
        self.actions: list[str] = []
        self.said: list[str] = []

    @property
    def published(self) -> bool:
        """Returns whether the exchange published `ExchangeRecorded`."""
        return self._published_event

    def bind(self, conversation_id: str, turn_id: str):
        """Names the conversation and turn the exchange answers."""
        self._where = (conversation_id, turn_id)
        self._publish()

    def end(self):
        """Marks the generation as ended."""
        self._ended = True
        self._publish()

    def hold(self):
        """Holds the publish for the heard text of one cut query."""
        self._held += 1

    def release(self):
        """Marks one held cut query's heard text as settled."""
        self._held -= 1
        self._publish()

    def _publish(self):
        if self._published or not self._ended or self._where is None or self._held:
            return
        self._published = True
        if not (self._always or self.actions or self.said):
            return
        conversation_id, turn_id = self._where
        self._published_event = True
        self._bus.publish(
            ExchangeRecorded(
                ts=time.time(),
                conversation_id=conversation_id,
                turn_id=turn_id,
                lines=[*self.context, *self.actions, *self.said],
            )
        )
