import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from contextvars import ContextVar
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.staged_action import StagedAction
from jarvis.ids import new_id
from jarvis.memory.turn_log import TurnLog
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text

CURRENT: ContextVar[tuple[str, str | None]] = ContextVar("approval_gate_task")

EXPIRY_TICK_S = 15.0
RECENT_TURNS = 20
CLOSE_WAIT_S = 30.0

QUESTION = "{owner}'s yes is needed for a step of {task_id}. Read back: «{readback}»"

UNBOUND = (
    "{owner} hears the read-back first: read it back to him from its [Approval] line when that "
    "line reaches you, then call confirm_action after his yes."
)

CONFIRM_DESCRIPTION = (
    "Approves the staged send or delete the gate has put to you, once {owner} has said yes to "
    "its read-back. The gate puts one staged action at a time to you as an [Approval] line that "
    "carries the exact read-back, and read-backs come from those lines alone: read the action "
    "back to him in your own words with every detail that line holds, in the turn the line "
    "reaches you, wait for his answer, and call this when his words mean yes. It acts on the "
    "action the gate put to you and approves it on his latest own words after you began the "
    "read-back, typed or in his recognised voice; words of other voices are skipped. When his "
    "latest own words decline, call drop_action. It returns the read-back it "
    "approved. The action then runs in the background, its outcome comes back to you as the "
    "task's next result, and the next staged action reaches you as a new [Approval] line. When "
    "it finds his answer unclear, the action keeps waiting for his next answer."
)

REFUSED = "{owner}'s answer is unclear, and the action is still waiting."

DROP_DESCRIPTION = (
    "Ends the staged send or delete the gate has put to you, once you have read its [Approval] "
    "line back and {owner} declines it or lets it go; the gate tells the task, and the next "
    "staged action reaches you as a new [Approval] line. When he wants a change, send it to the "
    "task with `message_task`."
)


class ApprovalGate:
    """The two-step gate on every send and delete, one action at a time.

    `stage` queues a read-back with the call that performs it, for the task of the running tool
    call (`bind` makes each handler such a call). The first queued action is presented: the gate
    puts its read-back to System 1 as an `[Approval]` question through `ask`. `present` binds it
    to the System 1 turn that spoke the question; `unpresented` offers an unheard question once
    more. `confirm_action` approves the presented action on the owner's latest own turn after
    that turn began, and runs it in the background. The confirming turn is the latest user turn
    since the read-back; when it fails the mode's owner test the action waits, the reply calls
    the answer unclear, and the log names the speaker and band of that turn. Earlier turns
    approve nothing.
    With `confirm` `strict`, the owner's own turn is a typed turn or one his voice speaks at
    band `known` (`OwnerTurn.refusal`). With `confirm` `general`, a turn in his voice at band
    `tentative` or `known` (`OwnerTurn.answer_refusal`) also approves when the latest user turn
    that started before the read-back is his own and ended within `expiry_s` seconds of it.
    `report` sends the outcome to the task.
    `drop_action` ends it and tells the task. `run` expires an action older than `expiry_s`;
    `end_task` removes a stopped or relaunched task's actions. `close` waits up to `wait_s` for
    running actions. Staged actions live in memory.
    """

    def __init__(
        self,
        turns: TurnLog,
        owner: OwnerTurn,
        owner_label: str,
        expiry_s: float,
        confirm: str,
        report: Callable[[str, str], Awaitable[str]],
        ask: Callable[[str, str | None, str, str, str], Awaitable[str]],
        resolve: Callable[[str, str], bool],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._turns = turns
        self._owner = owner
        self._owner_label = owner_label
        self._expiry_s = expiry_s
        self._confirm_mode = confirm
        self._report = report
        self._ask = ask
        self._resolve = resolve
        self._clock = clock
        self._sleep = sleep
        self._staged: dict[str, StagedAction] = {}
        self._ended: set[str] = set()
        self._carrying: set[asyncio.Task[None]] = set()
        self._closing = False

    def bind(
        self, task_id: str, core: str | None, tools: list[SdkMcpTool[Any]]
    ) -> list[SdkMcpTool[Any]]:
        """Returns `tools` with every handler running as a call of `task_id`."""
        return [
            tool(
                definition.name,
                definition.description,
                definition.input_schema,
                definition.annotations,
            )(self._within(task_id, core, definition.handler))
            for definition in tools
        ]

    async def call_as(
        self, task_id: str, core: str | None, work: Callable[[], Awaitable[Any]]
    ) -> Any:
        """Returns the result of `work`, run as a call of `task_id`."""
        token = CURRENT.set((task_id, core))
        try:
            return await work()
        finally:
            CURRENT.reset(token)

    def stage(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Stages `run` with its `readback` for the task of the running tool call."""
        try:
            task_id, core = CURRENT.get()
        except LookupError as error:
            raise RuntimeError("An action stages inside a task's tool call.") from error
        self._drop_expired()
        action = StagedAction(
            action_id=new_id("A"),
            readback=readback,
            staged_ts=self._clock(),
            run=run,
            task_id=task_id,
            question_id=new_id("Q"),
            core=core,
        )
        self._staged[action.action_id] = action
        logger.info("Staged {}: {}", action.action_id, readback)
        self._advance()
        return action.action_id

    def present(self, question_id: str, turn_id: str, ts: float):
        """Binds the presented action to the turn `turn_id`, started at `ts`, that spoke it."""
        action = self._presented()
        if action is not None and action.question_id == question_id:
            action.read_turn_id = turn_id
            action.read_ts = ts
            action.read_question_id = question_id
            logger.info("Presented {} in turn {}", action.action_id, turn_id)

    def unpresented(self, question_id: str):
        """Offers the presented action again once when its question `question_id` went unheard."""
        action = self._presented()
        if (
            action is None
            or action.question_id != question_id
            or action.read_question_id == question_id
            or action.reoffered
        ):
            return
        action.reoffered = True
        self._repeat(action)

    def ended(self, question_id: str) -> bool:
        """Returns whether `question_id` is the question of an action that left the gate."""
        return question_id in self._ended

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

    async def run(self):
        """Ends the presented action once it is older than `expiry_s`, every `EXPIRY_TICK_S` s."""
        while True:
            await self._sleep(EXPIRY_TICK_S)
            self._drop_expired()

    def end_task(self, task_id: str) -> int:
        """Removes each staged action of `task_id`, puts the next, and returns how many left."""
        return self._remove(task_id)

    async def close(self, wait_s: float = CLOSE_WAIT_S):
        """Waits up to `wait_s` seconds for every running action and every message to a task."""
        self._closing = True
        if self._carrying:
            _, running = await asyncio.wait(set(self._carrying), timeout=wait_s)
            if running:
                logger.warning(
                    "{} gate tasks run on at shutdown; each outcome is logged when it ends",
                    len(running),
                )

    def _within(
        self,
        task_id: str,
        core: str | None,
        handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
    ) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
        async def run(args: dict[str, Any]) -> dict[str, Any]:
            token = CURRENT.set((task_id, core))
            try:
                return await handler(args)
            finally:
                CURRENT.reset(token)

        return run

    def _presented(self) -> StagedAction | None:
        return next(iter(self._staged.values()), None)

    def _advance(self):
        action = self._presented()
        if action is None or action.put_ts is not None:
            return
        action.put_ts = self._clock()
        self._launch(self._put(action, self._question(action)))

    def _question(self, action: StagedAction) -> str:
        return QUESTION.format(
            owner=self._owner_label, task_id=action.task_id, readback=_spoken(action.readback)
        )

    def _repeat(self, action: StagedAction):
        self._settle(action)
        action.question_id = new_id("Q")
        self._launch(self._put(action, self._question(action)))
        logger.info("Put {} to System 1 again", action.action_id)

    def _settle(self, action: StagedAction):
        self._resolve(str(action.task_id), str(action.question_id))
        self._ended.add(str(action.question_id))

    def _remove(self, task_id: str) -> int:
        ended = [action for action in self._staged.values() if action.task_id == task_id]
        for action in ended:
            del self._staged[action.action_id]
            self._settle(action)
        self._advance()
        return len(ended)

    def _launch(self, work: Coroutine[Any, Any, None]):
        task = asyncio.create_task(work)
        self._carrying.add(task)
        task.add_done_callback(self._carrying.discard)

    async def _put(self, action: StagedAction, text: str):
        if self.ended(str(action.question_id)):
            return
        await self._ask(
            str(action.task_id), action.core, text, str(action.question_id), action.action_id
        )
        if self.ended(str(action.question_id)):
            self._resolve(str(action.task_id), str(action.question_id))

    async def _confirm(self, args: dict[str, Any]) -> dict[str, Any]:
        owner = self._owner_label
        action = self._presented()
        if action is None:
            return text(self._waiting_none())
        if self._expired(action):
            self._expire(action, self._expired_line(action))
            return text(f"The waiting action expired before {owner}'s yes; its task hears it.")
        if action.read_ts is None or action.read_question_id != action.question_id:
            return text(UNBOUND.format(owner=owner))
        turns = [
            *await self._turns.since(action.read_ts, "voice"),
            *await self._turns.since(action.read_ts, "text"),
        ]
        if not turns:
            return text(f"{owner} has yet to answer the read-back; wait for his words.")
        latest = max(turns, key=lambda turn: turn.t_start)
        reason = await self._owner.refusal(latest.turn_id)
        if (
            reason is not None
            and self._confirm_mode == "general"
            and await self._owner_before(action.read_ts)
        ):
            if await self._owner.answer_refusal(latest.turn_id) is None:
                reason = None
        if reason is not None:
            logger.info("Approval of {} waits: {}", action.action_id, reason)
            return text(REFUSED.format(owner=owner))
        if self._presented() is not action:
            return text(self._waiting_none())
        del self._staged[action.action_id]
        self._settle(action)
        self._launch(self._carry(action))
        self._advance()
        logger.info("Confirmed {} on turn {}", action.action_id, latest.turn_id)
        return text(
            f"Approved: «{_spoken(action.readback)}» runs now. Its outcome comes back to you as "
            "the task's next result."
        )

    async def _owner_before(self, read_ts: float) -> bool:
        """Returns whether the owner's own turn ended within `expiry_s` s before `read_ts`."""
        turns = await self._turns.recent(RECENT_TURNS, read_ts)
        users = [turn for turn in turns if turn.speaker == "user"]
        return (
            bool(users)
            and read_ts - users[-1].t_end <= self._expiry_s
            and await self._owner.holds(users[-1].turn_id)
        )

    async def _carry(self, action: StagedAction):
        action_id = action.action_id
        try:
            result = await action.run()
        except TimeoutError:
            logger.warning("Action {} timed out", action_id)
            line = (
                f"{action_id} timed out, and the action may have run. Before staging it again, "
                "check whether it took effect with the tool that lists the item: for a send, "
                "mail_search in the Sent mailbox; for a delete, the app's list or search tool."
            )
        except Exception as error:
            logger.warning("Action {} failed: {}", action_id, error)
            line = f"{action_id} failed: {error}"
        else:
            logger.info("Action {} ran: {}", action_id, result)
            line = f"{action_id} done: {result}"
        await self._tell(action, line)

    async def _tell(self, action: StagedAction, line: str):
        if self._closing:
            logger.info("Outcome of {} at shutdown: {}", action.action_id, line)
            return
        reply = await self._report(str(action.task_id), line)
        logger.info("Outcome of {} to {}: {}", action.action_id, action.task_id, reply)

    async def _drop(self, args: dict[str, Any]) -> dict[str, Any]:
        action = self._presented()
        if action is None:
            return text(self._waiting_none())
        del self._staged[action.action_id]
        self._settle(action)
        logger.info("Action {} not submitted: {} declined it", action.action_id, self._owner_label)
        self._launch(
            self._tell(
                action,
                f"{action.action_id} dropped: {self._owner_label} declined it; his next words "
                "reach you from the lead.",
            )
        )
        self._advance()
        return text(f"Dropped «{_spoken(action.readback)}»; the task hears it.")

    def _expired(self, action: StagedAction) -> bool:
        return action.put_ts is not None and self._clock() - action.put_ts > self._expiry_s

    def _expire(self, action: StagedAction, line: str):
        del self._staged[action.action_id]
        self._settle(action)
        logger.info("Action {} not submitted: the approval expired", action.action_id)
        self._launch(self._tell(action, line))
        self._advance()

    def _drop_expired(self):
        action = self._presented()
        if action is not None and self._expired(action):
            self._expire(action, self._expired_line(action))

    def _expired_line(self, action: StagedAction) -> str:
        return (
            f"{action.action_id} expired after {self._expiry_s:.0f} s waiting for "
            f"{self._owner_label}'s yes; stage it again on his new words."
        )

    def _waiting_none(self) -> str:
        return (
            f"No staged action waits for {self._owner_label}'s yes now; a staged send or delete "
            "reaches you as an [Approval] line."
        )


def _spoken(readback: str) -> str:
    one_line = " / ".join(line.strip() for line in readback.splitlines() if line.strip())
    return one_line.replace("«", '"').replace("»", '"')
