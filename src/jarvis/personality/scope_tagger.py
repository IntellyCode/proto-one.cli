import re

from jarvis.contracts import Channel
from jarvis.personality.time_sense import TimeSense

TASK_KEYWORDS = (
    ("wiki_summary", ("summarise", "summarize", "summary", "overview", "gist", "sum up")),
    (
        "wiki_fact",
        (
            "wiki",
            "page",
            "according to",
            "how many",
            "how much",
            "what year",
            "which year",
            "when did",
            "who wrote",
            "paper",
        ),
    ),
    (
        "opinion",
        (
            "do you think",
            "your view",
            "your opinion",
            "what do you make of",
            "do you agree",
            "should i",
            "would you",
        ),
    ),
    (
        "planning",
        ("plan", "plans", "planning", "schedule", "tomorrow", "next week", "deadline", "agenda"),
    ),
)


class ScopeTagger:
    """Keyword router that tags a turn with its channel, task type and time-of-day band.

    The task type is the first of `wiki_summary`, `wiki_fact`, `opinion` and `planning` with a
    keyword in the text as a whole word or phrase; a text matching none of them is `chat`.
    """

    def __init__(self, time: TimeSense):
        self._time = time

    def tags(self, text: str, channel: Channel, now: float) -> list[str]:
        """Returns `[channel, task type, time band]` for a turn."""
        lowered = text.lower()
        task = next(
            (
                name
                for name, keywords in TASK_KEYWORDS
                if any(re.search(rf"\b{re.escape(keyword)}\b", lowered) for keyword in keywords)
            ),
            "chat",
        )
        return [channel, task, self._time.band(now)]
