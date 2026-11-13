import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.contracts import Intention, SignalLine, SpeechProposal
from jarvis.intentions.intention_clock import IntentionClock
from jarvis.intentions.intention_store import IntentionStore
from jarvis.intentions.intention_tools import IntentionTools
from jarvis.memory.database import Database
from jarvis.signals.signal_renderer import SignalRenderer


class Intentions:
    """What Jarvis holds to do or say later, its clock and its tools.

    `run` proposes the clock's due intentions and closes the delivered ones until cancelled,
    `lines` gives System 2 the open cue intentions of a pass, and `tools` returns the three tools
    System 1 calls.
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

    async def lines(self, now: float) -> list[str]:
        """Returns the room lines of the open cue intentions at `now`."""
        return [
            SignalRenderer().render(
                [
                    SignalLine(
                        tag="Tasks",
                        label=None,
                        text=f"intention {intention.intention_id} waits for: {intention.cue} | "
                        f"{intention.text}",
                    )
                ]
            )
            for intention in await self._store.open()
            if intention.cue is not None
        ]

    async def run(self) -> None:
        """Proposes due intentions and closes delivered ones until cancelled."""
        await self._clock.run()
