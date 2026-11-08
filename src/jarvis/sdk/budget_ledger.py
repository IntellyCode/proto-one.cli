from typing import get_args

from jarvis.config.budget_config import BudgetConfig
from jarvis.contracts.literals import Role
from jarvis.sdk.run_sink import RunSink


class BudgetLedger:
    """Daily spending gate per role, read from the run sink against `BudgetConfig.daily_usd`."""

    def __init__(self, sink: RunSink, config: BudgetConfig):
        self._sink = sink
        self._config = config

    async def allows(self, *roles: Role) -> bool:
        """Returns whether every role is below its daily cap; a role without a cap is allowed."""
        for role in roles:
            cap = self._config.daily_usd.get(role)
            if cap is not None and await self._sink.spent_today(role) >= cap:
                return False
        return True

    async def spent_today(self) -> float:
        """Returns the USD spent today across every role."""
        return sum([await self._sink.spent_today(role) for role in get_args(Role)])
