class MigrationError(RuntimeError):
    """A schema migration check found `found` where it expected `expected` in `table`."""

    def __init__(self, table: str, expected: int, found: int) -> None:
        super().__init__(f"migration check of {table}: expected {expected}, found {found}")
        self.table = table
        self.expected = expected
        self.found = found
