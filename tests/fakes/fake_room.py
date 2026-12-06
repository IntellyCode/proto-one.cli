class FakeRoom:
    """`Room` stand-in whose `quiet()` answer the test sets with `loud`."""

    def __init__(self) -> None:
        self.loud = False

    def quiet(self) -> bool:
        """Returns whether nobody speaks."""
        return not self.loud
