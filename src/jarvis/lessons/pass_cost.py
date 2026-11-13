class PassCost:
    """The summed USD cost of one lessons pass.

    The total is None until a cost arrives; each added cost then joins the sum, and an added None
    leaves the total as it is.
    """

    def __init__(self) -> None:
        self._total: float | None = None

    def add(self, cost: float | None) -> None:
        """Adds `cost` to the total; a None cost leaves it as it is."""
        if cost is None:
            return
        self._total = cost if self._total is None else self._total + cost

    @property
    def total(self) -> float | None:
        """The sum of the added costs, or None when none arrived."""
        return self._total
