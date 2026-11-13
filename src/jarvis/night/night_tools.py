import time
from collections.abc import Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.contracts import Intention
from jarvis.ids import new_id
from jarvis.intentions.intention_store import IntentionStore
from jarvis.night.briefing_store import BriefingStore

SLEEP_ON_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {
            "type": "string",
            "description": "The question to think over tonight, in the person's words.",
        }
    },
    "required": ["question"],
}

BRIEFING_SCHEMA = {"type": "object", "properties": {}}

READ_ONLY = ToolAnnotations(readOnlyHint=True)


class NightTools:
    """System 1's night tools: `sleep_on` for tonight and `briefing` for the morning."""

    def __init__(
        self,
        intentions: IntentionStore,
        briefings: BriefingStore,
        conversation: Callable[[], tuple[str | None, str | None]],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._intentions = intentions
        self._briefings = briefings
        self._conversation = conversation
        self._clock = clock
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "sleep_on",
                "Holds a question to think over tonight, when someone asks you to sleep on it "
                "or to have something ready for tomorrow; one of your cores works on it in the "
                "quiet hours and its answer leads the morning briefing.",
                SLEEP_ON_SCHEMA,
            )(self._sleep_on),
            tool(
                "briefing",
                "Returns the morning briefing: what you read and noticed overnight, the "
                "answers to the night's questions, and what is due today.",
                BRIEFING_SCHEMA,
                READ_ONLY,
            )(self._briefing),
        ]

    async def _sleep_on(self, args: dict[str, Any]) -> dict[str, Any]:
        question = args["question"]
        intention = Intention(
            intention_id=new_id("I"),
            kind="night",
            text=question,
            trigger="night",
            due_ts=None,
            cue=None,
            status="open",
            created_ts=self._clock(),
            turn_id=self._conversation()[1],
        )
        await self._intentions.add(intention)
        return _text(f"Held {intention.intention_id} for tonight: {question}")

    async def _briefing(self, args: dict[str, Any]) -> dict[str, Any]:
        briefing = await self._briefings.latest()
        if briefing is None:
            return _text("No briefing yet; the next one comes after the quiet hours.")
        await self._briefings.read(briefing.day, self._clock())
        return _text(briefing.text)


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
