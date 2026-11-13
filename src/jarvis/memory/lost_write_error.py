class LostWriteError(RuntimeError):
    """Writes to one table absent or changed on the read-back inside the transaction, before commit.

    `table` names the table and `ids` the keys of the rows that differ.
    """

    def __init__(self, table: str, ids: list[str]) -> None:
        super().__init__(f"writes to {table} lost on read-back before commit: {', '.join(ids)}")
        self.table = table
        self.ids = ids
