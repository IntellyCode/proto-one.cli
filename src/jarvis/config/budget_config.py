from pydantic import BaseModel, PositiveFloat

from jarvis.contracts.literals import Role


class BudgetConfig(BaseModel):
    """Daily spending caps in USD per role; a role absent from `daily_usd` is metered uncapped."""

    daily_usd: dict[Role, PositiveFloat]
