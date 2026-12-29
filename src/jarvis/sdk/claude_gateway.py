import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeSDKClient
from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.config.budget_config import BudgetConfig
from jarvis.config.claude_config import ClaudeConfig
from jarvis.config.usage_config import UsageConfig
from jarvis.contracts.literals import Effort, Role
from jarvis.memory.kv_store import KvStore
from jarvis.personality.owner_name import OwnerName
from jarvis.sdk.budget_ledger import BudgetLedger
from jarvis.sdk.client_factory import ClientFactory
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.run_sink import RunSink
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.usage_gate import UsageGate
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.tools import Access

PROBE_PROMPT = "Reply with the single word: ready."


class ClaudeGateway:
    """The single entry point to Claude: opens metered sessions and answers budget checks.

    `access` holds the path rules of the sessions with file tools.

    The gateway composes its `UsageGate` from the usage settings and a store. `open()` raises
    `UsagePausedError` with the gate's refusal line while usage is spent, and a session opened with
    `bypass=True` is the probe that checks whether usage returned. `ask_once()` runs one question
    in a fresh session and closes the session whatever the outcome. `allows()` folds the
    gate into the daily budget check, and `spent_today()` reports the day's spend across every
    role. `probe()` asks the one-word question of the probe role, at
    the configured budget and timeout, and returns whether Claude answered.
    """

    def __init__(
        self,
        claude: ClaudeConfig,
        budget: BudgetConfig,
        sink: RunSink,
        bus: EventBus,
        usage: UsageConfig | None = None,
        store: KvStore | None = None,
        owner: OwnerName | None = None,
        probe_prompt: Path | None = None,
        probe_cwd: Path | None = None,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        access: Access | None = None,
    ):
        self._factory = ClientFactory(claude, access)
        self._ledger = BudgetLedger(sink, budget)
        self._sink = sink
        self._bus = bus
        self._usage = usage
        self._gate = (
            None if usage is None or store is None else UsageGate(usage, store, owner, now, sleep)
        )
        self._probe_prompt = probe_prompt
        self._probe_cwd = probe_cwd

    @property
    def usage(self) -> UsageGate | None:
        """Returns the usage gate, or None when the gateway runs without one."""
        return self._gate

    @property
    def available(self) -> bool:
        """Returns whether Claude usage is available."""
        return self._gate is None or self._gate.available

    @property
    def refusal(self) -> str:
        """Returns the gate's refusal line, empty when the gateway runs without a usage gate."""
        return "" if self._gate is None else self._gate.refusal()

    async def open(
        self,
        role: Role,
        effort: Effort,
        job_id: str,
        *,
        bypass: bool = False,
        **option_kwargs: Any,
    ) -> SdkSession:
        """Connects a client for `role` at `effort` and returns its session.

        Args:
            role: The role, which selects the model alias.
            effort: The effort level of the client.
            job_id: The job the session's runs are metered under.
            bypass: Whether the session skips the usage gate; the probe sets it.
            **option_kwargs: The keyword arguments of `ClientFactory.options`.

        Returns:
            The connected session.

        Raises:
            UsagePausedError: When usage is spent and `bypass` is False.
        """
        if not bypass and self._gate is not None and not self._gate.available:
            raise UsagePausedError(self._gate.refusal())
        client = ClaudeSDKClient(self._factory.options(role, effort, **option_kwargs))
        await client.connect()
        logger.debug("Session opened: role={} job={} bypass={}", role, job_id, bypass)
        return SdkSession(
            client,
            role,
            job_id,
            self._sink,
            self._bus,
            gate=self._gate,
        )

    async def ask_once(
        self,
        role: Role,
        prompt: str,
        system_prompt: Path,
        cwd: Path,
        max_budget_usd: float | None,
        *,
        effort: Effort,
        job_id: str,
        **option_kwargs: Any,
    ) -> tuple[str, RunResult]:
        """Asks `role` one question in a fresh session and returns its text and result.

        The call creates `cwd`, opens a session at `effort` metered under `job_id`, asks `prompt`
        with `system_prompt`, and closes the session in a `finally` that runs on success, on an
        exception, on cancellation and on `UsagePausedError`.

        Args:
            role: The role, which selects the model alias.
            prompt: The question sent to the session.
            system_prompt: The absolute path of the system prompt file.
            cwd: The absolute working directory; created when absent.
            max_budget_usd: The USD cap of the session.
            effort: The effort level of the session.
            job_id: The job the session's runs are metered under.
            **option_kwargs: Further keyword arguments of `ClientFactory.options`.

        Returns:
            The assistant text of the query and its `RunResult`.

        Raises:
            UsagePausedError: When usage is spent during the query.
        """
        cwd.mkdir(parents=True, exist_ok=True)
        session = None
        try:
            session = await self.open(
                role,
                effort,
                job_id,
                system_prompt=system_prompt,
                cwd=cwd,
                max_budget_usd=max_budget_usd,
                **option_kwargs,
            )
            return await session.text(prompt)
        finally:
            if session is not None:
                await session.close()

    async def allows(self, *roles: Role) -> bool:
        """Returns whether every role is within its daily budget and usage is available."""
        return self.available and await self._ledger.allows(*roles)

    async def spent_today(self) -> float:
        """Returns today's USD spend across every role."""
        return await self._ledger.spent_today()

    async def probe(self) -> bool:
        """Asks one word of the probe role and returns whether Claude answered."""
        if (
            self._gate is None
            or self._usage is None
            or self._probe_prompt is None
            or self._probe_cwd is None
        ):
            return False
        self._probe_cwd.mkdir(parents=True, exist_ok=True)
        session = None
        try:
            session = await self.open(
                "probe",
                "low",
                "usage-probe",
                bypass=True,
                system_prompt=self._probe_prompt,
                cwd=self._probe_cwd,
                max_budget_usd=self._usage.probe_budget_usd,
            )
            _, result = await asyncio.wait_for(
                session.text(PROBE_PROMPT), self._usage.probe_timeout_s
            )
            answered = not result.is_error
            logger.debug("Usage probe answered: answered={}", answered)
            return answered
        except UsagePausedError:
            logger.debug("Usage probe met the limit")
            return False
        except Exception:
            logger.exception("Usage probe failed")
            return False
        finally:
            if session is not None:
                try:
                    await session.close()
                except Exception:
                    logger.exception("Usage probe close failed")
