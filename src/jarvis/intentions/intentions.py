import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.contracts import Intention, Notice
from jarvis.ids import new_id
from jarvis.intentions.intention_clock import IntentionClock
from jarvis.intentions.intention_store import IntentionStore
from jarvis.intentions.intention_tools import IntentionTools
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore

SPOKEN = "%a %d %b %H:%M"
"""The local time of an intention, as System 1 reads it."""
HELD_INTENTION = "memory_pass.intention."


class Intentions:
    """What Jarvis holds to do or say later, its clock and its tools.

    `hold` stores one, `held` lists them for a prompt, `run` publishes the clock's due
    intentions and closes the told ones until cancelled, and `tools` returns the three tools
    System 1 calls.

    Args:
        database: The open database.
        publish: Takes the notice of a due intention.
        parse: Returns the epoch time of a local date-time in the configured zone.
        local: Returns an epoch time as a datetime in the configured zone.
        told: Returns which of the given intention ids System 1 was told.
        clock: Returns the epoch time now.
        sleep: Waits between two ticks of the clock.
        tick_s: Seconds between two ticks.
    """

    def __init__(
        self,
        database: Database,
        publish: Callable[[Notice], None],
        parse: Callable[[str], float],
        local: Callable[[float], datetime],
        told: Callable[[list[str]], Awaitable[set[str]]],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        tick_s: float = 15.0,
    ) -> None:
        self._store = IntentionStore(database)
        self._kv = KvStore(database)
        self._local = local
        self._now = clock

        def time_text(ts: float) -> str:
            return local(ts).strftime(SPOKEN)

        self._clock = IntentionClock(
            self._store,
            publish,
            time_text,
            told,
            clock=clock,
            sleep=sleep,
            tick_s=tick_s,
        )
        self._tools = IntentionTools(self._store, self.hold, parse, time_text, clock)

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns the tools System 1 calls, in server order."""
        return self._tools.tools

    async def hold(self, text: str, due_ts: float, slug: str | None = None) -> Intention:
        """Stores an open intention and returns it.

        Args:
            text: What to do or say.
            due_ts: The epoch time it is due.
            slug: The thread it serves. A slug holds one open intention: the one it held before
                closes as dropped.
        """
        intention = Intention(
            intention_id=new_id("I"),
            text=text,
            due_ts=due_ts,
            status="open",
            created_ts=self._now(),
        )
        if slug is not None:
            if previous := await self._kv.get(HELD_INTENTION + slug):
                await self._store.close(previous, "dropped", self._now())
            await self._kv.set(HELD_INTENTION + slug, intention.intention_id)
        await self._store.add(intention)
        return intention

    async def held(self, time_format: str = SPOKEN) -> list[str]:
        """Returns one `<local time> | <text>` line per open clock intention, oldest first.

        Args:
            time_format: The `strftime` format of the time.
        """
        return [
            f"{self._local(intention.due_ts).strftime(time_format)} | {intention.text}"
            for intention in await self._store.open()
            if intention.due_ts is not None
        ]

    async def run(self) -> None:
        """Publishes due intentions and closes told ones until cancelled."""
        await self._clock.run()
