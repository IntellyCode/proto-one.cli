import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.staged_action import StagedAction
from jarvis.ids import new_id
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text

CLOSE_WAIT_S = 30.0

CONFIRM_DESCRIPTION = (
    "Sends what the send tools staged, once {owner} has said yes to the read-back. A send tool "
    "returns the full read-back: read it to him in your own words with every detail it holds, "
    "and wait for his answer. Call this in your reply to his next words when they mean yes; "
    "his yes sends every staged send. The sends run in the background and their outcome "
    "reaches you as a [Status] line."
)

DROP_DESCRIPTION = (
    "Drops every staged send when {owner} says no to the read-back or lets it go."
)

UNANSWERED = "{owner} has yet to answer the read-back; wait for his words."


class ApprovalGate:
    """The owner's yes on every send.

    `stage(readback, run)` holds a send with its full read-back and returns its id; the send tool
    returns the read-back to System 1, which reads it to the owner. `confirm_action` sends every
    staged send when System 1 calls it on a user turn that starts after the staging, the latest
    one (`OwnerTurn.confirmation`). `drop_action` drops them. Each send runs in the background, and
    `report` hears its outcome line. `close` waits up to `wait_s` for running sends. Staged
    sends live in memory.
    """

    def __init__(
        self,
        owner: OwnerTurn,
        owner_label: str,
        report: Callable[[str], Awaitable[Any]],
        clock: Callable[[], float] = time.time,
    ):
        self._owner = owner
        self._owner_label = owner_label
        self._report = report
        self._clock = clock
        self._staged: dict[str, StagedAction] = {}
        self._carrying: set[asyncio.Task[None]] = set()
        self._closing = False

    def stage(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Stages the send `run` with its full `readback` and returns its id."""
        action = StagedAction(
            action_id=new_id("A"), readback=readback, staged_ts=self._clock(), run=run
        )
        self._staged[action.action_id] = action
        logger.info("Staged {}: {}", action.action_id, readback)
        return action.action_id

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding `confirm_action` and `drop_action`."""
        return [
            tool(
                "confirm_action",
                CONFIRM_DESCRIPTION.format(owner=self._owner_label),
                EMPTY_SCHEMA,
            )(self._confirm),
            tool(
                "drop_action",
                DROP_DESCRIPTION.format(owner=self._owner_label),
                EMPTY_SCHEMA,
            )(self._drop),
        ]

    async def close(self, wait_s: float = CLOSE_WAIT_S):
        """Waits up to `wait_s` seconds for every running send."""
        self._closing = True
        if self._carrying:
            _, running = await asyncio.wait(set(self._carrying), timeout=wait_s)
            if running:
                logger.warning(
                    "{} sends run on at shutdown; each outcome is logged when it ends",
                    len(running),
                )

    async def _confirm(self, args: dict[str, Any]) -> dict[str, Any]:
        owner = self._owner_label
        if not self._staged:
            return text(f"No send waits for {owner}'s yes now.")
        latest = max(action.staged_ts for action in self._staged.values())
        answer = await self._owner.confirmation(latest)
        if answer.turn_id is None:
            return text(UNANSWERED.format(owner=owner))
        actions, self._staged = list(self._staged.values()), {}
        for action in actions:
            self._launch(self._carry(action))
            logger.info("Confirmed {} on turn {}", action.action_id, answer.turn_id)
        listed = " ".join(f"«{_spoken(action.readback)}»" for action in actions)
        return text(f"Approved: {listed} runs now; its outcome reaches you as a [Status] line.")

    async def _drop(self, args: dict[str, Any]) -> dict[str, Any]:
        actions, self._staged = list(self._staged.values()), {}
        if not actions:
            return text(f"No send waits for {self._owner_label}'s yes now.")
        for action in actions:
            logger.info("Send {} dropped: {} declined it", action.action_id, self._owner_label)
        return text("Dropped: " + " ".join(f"«{_spoken(a.readback)}»" for a in actions))

    def _launch(self, work: Coroutine[Any, Any, None]):
        task = asyncio.create_task(work)
        self._carrying.add(task)
        task.add_done_callback(self._carrying.discard)

    async def _carry(self, action: StagedAction):
        action_id = action.action_id
        try:
            result = await action.run()
        except TimeoutError:
            logger.warning("Send {} timed out", action_id)
            line = (
                f"The send «{_spoken(action.readback)}» timed out and may have gone. Check "
                "whether it took effect before staging it again: for mail, mail_search in the "
                "Sent mailbox."
            )
        except Exception as error:
            logger.warning("Send {} failed: {}", action_id, error)
            line = f"The send «{_spoken(action.readback)}» failed: {error}"
        else:
            logger.info("Send {} ran: {}", action_id, result)
            line = f"The send «{_spoken(action.readback)}» is done: {result}"
        if self._closing:
            logger.info("Outcome of {} at shutdown: {}", action_id, line)
            return
        await self._report(line)


def _spoken(readback: str) -> str:
    one_line = " / ".join(line.strip() for line in readback.splitlines() if line.strip())
    return one_line.replace("«", '"').replace("»", '"')
