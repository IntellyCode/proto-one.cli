import time
from collections.abc import Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.contracts import Intention
from jarvis.ids import new_id
from jarvis.intentions.intention_store import IntentionStore

HOLD_INTENTION_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {
            "type": "string",
            "description": (
                "What to do or say, as the person asked it, for example 'remind them to call "
                "Alex about the lease'."
            ),
        },
        "at": {
            "type": "string",
            "description": (
                "The local time to do it, ISO 8601, for example 2026-11-14T09:30."
            ),
        },
        "cue": {
            "type": "string",
            "description": (
                "The topic or event that brings it back, in words, for example 'when the grant "
                "comes up'."
            ),
        },
    },
    "required": ["text"],
}

DROP_INTENTION_SCHEMA = {
    "type": "object",
    "properties": {"intention_id": {"type": "string", "description": "The id, I-..."}},
    "required": ["intention_id"],
}

LIST_INTENTIONS_SCHEMA = {"type": "object", "properties": {}}

READ_ONLY = ToolAnnotations(readOnlyHint=True)


class IntentionTools:
    """The in-process MCP server `jarvis` with System 1's tools for what it holds to do later.

    `hold_intention` stores an intention at a clock time, on a cue, or both; `list_intentions`
    returns the open ones; `drop_intention` closes one as dropped.
    """

    def __init__(
        self,
        store: IntentionStore,
        conversation: Callable[[], tuple[str | None, str | None]],
        parse: Callable[[str], float],
        time_text: Callable[[float], str],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._conversation = conversation
        self._parse = parse
        self._time_text = time_text
        self._clock = clock
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "hold_intention",
                "Holds something you will do or say yourself later, while you run: at a clock "
                "time, when a topic or event comes up, or both; at its time you say it aloud. "
                "For a reminder that alerts the owner on his phone and Mac, `reminder_add` puts "
                "it in the Reminders app. After the call, read back in a few words what you will "
                "do and when.",
                HOLD_INTENTION_SCHEMA,
            )(self._hold),
            tool(
                "list_intentions",
                "Lists what you hold to do later.",
                LIST_INTENTIONS_SCHEMA,
                READ_ONLY,
            )(self._list),
            tool(
                "drop_intention",
                "Drops something you held to do later, when it is done or called off.",
                DROP_INTENTION_SCHEMA,
            )(self._drop),
        ]

    async def _hold(self, args: dict[str, Any]) -> dict[str, Any]:
        text = args["text"]
        at = args.get("at") or None
        cue = args.get("cue") or None
        if at is None and cue is None:
            return _text("Say when: a time, a topic, or both.")
        due_ts = None
        if at is not None:
            try:
                due_ts = self._parse(at)
            except ValueError:
                return _text(f"{at} is not a time I can read; give it as 2026-11-14T09:30.")
            if due_ts <= self._clock():
                return _text(f"{at} has passed; give a time still to come.")
        if at is not None and cue is not None:
            trigger = "both"
        else:
            trigger = "clock" if at is not None else "cue"
        intention = Intention(
            intention_id=new_id("I"),
            text=text,
            trigger=trigger,
            due_ts=due_ts,
            cue=cue,
            status="open",
            created_ts=self._clock(),
            turn_id=self._conversation()[1],
        )
        await self._store.add(intention)
        when = _when(intention, self._time_text)
        return _text(f"Held as {intention.intention_id}: {text}; {when}.")

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        intentions = await self._store.open()
        if not intentions:
            return _text("You hold nothing for later.")
        return _text(
            "\n".join(
                f"{intention.intention_id} | {intention.text} | "
                f"{_when(intention, self._time_text)}"
                for intention in intentions
            )
        )

    async def _drop(self, args: dict[str, Any]) -> dict[str, Any]:
        intention_id = args["intention_id"]
        if await self._store.close(intention_id, "dropped", self._clock()):
            return _text(f"Dropped {intention_id}.")
        return _text(f"No open intention {intention_id}.")


def _when(intention: Intention, time_text: Callable[[float], str]) -> str:
    if intention.trigger == "curiosity":
        return "while you read on your own"
    if intention.trigger == "night":
        return "tonight"
    parts = []
    if intention.due_ts is not None:
        parts.append(f"at {time_text(intention.due_ts)}")
    if intention.cue is not None:
        parts.append(f"when {intention.cue}")
    return " or ".join(parts)


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
