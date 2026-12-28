import asyncio
import time

from loguru import logger

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.contracts import ExchangeRecorded, ExchangeSummary
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway

ROLE = "exchange"
JOB = "exchange-summary"
DRAIN_TIMEOUT_S = 20.0


class ExchangeSummarizer:
    """Summarises the tool calls of each fixed exchange, one background Haiku query per exchange.

    `run()` follows `ExchangeRecorded` on the bus. Each exchange with at least one `[Action]` line
    starts a task that asks the `exchange` role `exchange_summary.md` at effort low, capped at
    `max_budget_usd`, and stores the reply through `ExchangeLog.append`. A reply that is an error
    or empty logs a warning with its ref and the error kind, and stores nothing. `drain()` waits
    for the running tasks, up to `DRAIN_TIMEOUT_S` seconds, and cancels those still running.

    Args:
        bus: The event bus.
        gateway: The Claude gateway.
        prompts: The prompt library.
        log: The store of exchange summaries.
        max_budget_usd: The USD cap of each session, `responder.exchange_budget_usd`.
    """

    def __init__(
        self,
        bus: EventBus,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        log: ExchangeLog,
        turns: TurnLog,
        max_budget_usd: float,
    ):
        self._bus = bus
        self._turns = turns
        self._gateway = gateway
        self._prompts = prompts
        self._log = log
        self._max_budget_usd = max_budget_usd
        self._subscription: Subscription | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    async def run(self):
        """Starts a summary task for each exchange with tool calls until cancelled."""
        self._subscription = self._bus.subscribe(ExchangeRecorded)
        try:
            async for event in self._subscription:
                if any(line.startswith("[Action]") for line in event.lines) and not (
                    self._turns.off_record_in(event.conversation_id)
                ):
                    task = asyncio.create_task(self._summarize(event))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
        finally:
            self._subscription.close()

    async def drain(self):
        """Waits for the running summary tasks, then cancels any still running after the guard."""
        if not self._tasks:
            return
        _, pending = await asyncio.wait(self._tasks, timeout=DRAIN_TIMEOUT_S)
        for task in pending:
            task.cancel()

    async def _summarize(self, event: ExchangeRecorded):
        system_prompt = self._prompts.file("exchange_summary")
        started = time.monotonic()
        try:
            text, result = await self._gateway.ask_once(
                ROLE,
                "\n".join(event.lines),
                system_prompt,
                system_prompt.parents[1] / ROLE,
                self._max_budget_usd,
                effort="low",
                job_id=JOB,
            )
            text = text.strip()
            if result.is_error or not text:
                raise ValueError("reply is an error or empty")
            await self._log.append(
                ExchangeSummary(
                    ref=event.turn_id,
                    conversation_id=event.conversation_id,
                    ts=event.ts,
                    summary=text,
                )
            )
            actions = sum(line.startswith("[Action]") for line in event.lines)
            logger.debug(
                "Exchange summarised: ref={} tools={} took_s={:.1f}",
                event.turn_id,
                actions,
                time.monotonic() - started,
            )
        except Exception as error:
            logger.warning(
                "Exchange summary failed: ref={} error={}", event.turn_id, type(error).__name__
            )
