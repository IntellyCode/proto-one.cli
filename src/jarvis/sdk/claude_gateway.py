from typing import Any

from claude_agent_sdk import ClaudeSDKClient

from jarvis.bus.event_bus import EventBus
from jarvis.config.budget_config import BudgetConfig
from jarvis.config.claude_config import ClaudeConfig
from jarvis.contracts.literals import Effort, Role
from jarvis.sdk.budget_ledger import BudgetLedger
from jarvis.sdk.client_factory import ClientFactory
from jarvis.sdk.run_sink import RunSink
from jarvis.sdk.sdk_session import SdkSession


class ClaudeGateway:
    """The single entry point to Claude: opens metered sessions and answers budget checks."""

    def __init__(self, claude: ClaudeConfig, budget: BudgetConfig, sink: RunSink, bus: EventBus):
        self._factory = ClientFactory(claude)
        self._ledger = BudgetLedger(sink, budget)
        self._sink = sink
        self._bus = bus

    async def open(
        self, role: Role, effort: Effort, job_id: str, **option_kwargs: Any
    ) -> SdkSession:
        """Connects a client for `role` at `effort` and returns its session.

        Args:
            role: The role, which selects the model alias.
            effort: The effort level of the client.
            job_id: The job the session's runs are metered under.
            **option_kwargs: The keyword arguments of `ClientFactory.options`.

        Returns:
            The connected session.
        """
        client = ClaudeSDKClient(self._factory.options(role, effort, **option_kwargs))
        await client.connect()
        return SdkSession(client, role, job_id, self._sink, self._bus)

    async def allows(self, role: Role) -> bool:
        """Returns whether `role` is within its daily budget."""
        return await self._ledger.allows(role)
