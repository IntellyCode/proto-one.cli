from jarvis.config.budget_config import BudgetConfig
from jarvis.contracts.literals import Role
from jarvis.sdk.run_sink import RunSink


class BudgetLedger:
    """Daily spending gate per role, read from the run sink against `BudgetConfig.daily_usd`."""

    def __init__(self, sink: RunSink, config: BudgetConfig):
        self._sink = sink
        self._config = config

    async def allows(self, role: Role) -> bool:
        """Returns whether `role` is below its daily cap; a role without a cap is always allowed."""
        cap = self._config.daily_usd.get(role)
        return cap is None or await self._sink.spent_today(role) < cap
