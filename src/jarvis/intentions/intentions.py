import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.contracts import Intention, SpeechProposal
from jarvis.intentions.intention_clock import IntentionClock
from jarvis.intentions.intention_store import IntentionStore
from jarvis.intentions.intention_tools import IntentionTools
from jarvis.memory.database import Database


class Intentions:
    """What Jarvis holds to do or say later, its clock and its tools.

    `run` proposes the clock's due intentions and closes the delivered ones until cancelled,
    `held` gives the session prompt the open clock intentions, and `tools` returns the three
    tools System 1 calls.
    """

    def __init__(
        self,
        database: Database,
        propose: Callable[[SpeechProposal], Awaitable[Any]],
        parse: Callable[[str], float],
        time_text: Callable[[float], str],
        conversation: Callable[[], tuple[str | None, str | None]],
        delivered: Callable[[float], Awaitable[set[str]]],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        tick_s: float = 15.0,
    ) -> None:
        self._store = IntentionStore(database)
        self._time_text = time_text
        self._clock = IntentionClock(
            self._store,
            propose,
            time_text,
            delivered,
            clock=clock,
            sleep=sleep,
            tick_s=tick_s,
        )
        self._tools = IntentionTools(self._store, conversation, parse, time_text, clock)

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns the tools System 1 calls, in server order."""
        return self._tools.tools

    async def open(self) -> list[Intention]:
        """Returns the open intentions, oldest first."""
        return await self._store.open()

    async def held(self) -> list[str]:
        """Returns one `<local time> | <text>` line per open clock intention, oldest first."""
        return [
            f"{self._time_text(intention.due_ts)} | {intention.text}"
            for intention in await self._store.open()
            if intention.trigger in ("clock", "both") and intention.due_ts is not None
        ]

    async def run(self) -> None:
        """Proposes due intentions and closes delivered ones until cancelled."""
        await self._clock.run()
