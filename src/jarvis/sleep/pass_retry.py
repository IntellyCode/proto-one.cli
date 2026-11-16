import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.sleep_config import SleepConfig
from jarvis.contracts import MaintenanceFinished
from jarvis.contracts.literals import Role
from jarvis.memory.conversation_store import ConversationStore, PassName

LABELS: dict[PassName, str] = {"ingest": "Ingest", "capture": "Capture"}


class PassRetry:
    """The retry schedule of one end pass over conversations.

    `guard` wraps the pass's job. Each failure of the job counts against its conversation: below
    `config.ingest_max_attempts` failures the conversation waits `config.ingest_backoff_s *
    2 ** (failures - 1)` seconds before its next pass; the last failure parks it, logs one ERROR
    line and publishes a `MaintenanceFinished` under `role` with the same line, which names the
    conversation and the exception. `ConversationStore.rearm` returns parked conversations at
    start.

    Args:
        conversations: The conversation store.
        bus: The event bus, which carries `MaintenanceFinished`.
        config: The sleep configuration.
        name: The pass, `ingest` or `capture`.
        role: The role a parked pass is reported under.
    """

    def __init__(
        self,
        conversations: ConversationStore,
        bus: EventBus,
        config: SleepConfig,
        name: PassName,
        role: Role,
    ) -> None:
        self._conversations = conversations
        self._bus = bus
        self._config = config
        self._name = name
        self._role = role

    def guard(
        self, job: Callable[[str], Awaitable[Any]]
    ) -> Callable[[str], Awaitable[Any]]:
        """Returns `job` counting each exception against its conversation and raising it on."""

        async def guarded(conversation_id: str) -> Any:
            try:
                return await job(conversation_id)
            except Exception as error:
                await self._failed(conversation_id, error)
                raise

        guarded.__qualname__ = job.__qualname__
        return guarded

    async def _failed(self, conversation_id: str, error: Exception) -> None:
        failures = await self._conversations.failed(self._name, conversation_id)
        if failures < self._config.ingest_max_attempts:
            delay = self._config.ingest_backoff_s * 2 ** (failures - 1)
            await self._conversations.defer(self._name, conversation_id, time.time() + delay)
            logger.info(
                "{} of {} failed {} times; next attempt in {:.0f} s",
                LABELS[self._name], conversation_id, failures, delay,
            )
            return
        await self._conversations.park(self._name, conversation_id)
        reason = " ".join(f"{type(error).__name__}: {error}".split())
        summary = (
            f"{LABELS[self._name]} of {conversation_id} parked after {failures} failures: {reason}"
        )
        logger.error("{}", summary)
        self._bus.publish(
            MaintenanceFinished(
                ts=time.time(), role=self._role, job_id=conversation_id, summary=summary,
                cost_usd=None,
            )
        )
