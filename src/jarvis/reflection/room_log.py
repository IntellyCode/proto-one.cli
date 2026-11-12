DEDUPLICATED = ("[Context]", "[Task]", "[Memory]", "[Hearing]")


class RoomLog:
    """The paradigm lines of one conversation as System 2 reads them, with a cursor.

    `append` adds lines at the end, keeping a context, task, memory or hearing line once. `pending`
    returns the lines after the cursor and `advance` moves the cursor past the first `n` of them,
    so each pass sends only what is new.
    """

    def __init__(self):
        self._lines: list[str] = []
        self._cursor = 0

    def append(self, lines: list[str]):
        """Adds `lines` at the end.

        A context, task, memory or hearing line already in the log is kept once.
        """
        for line in lines:
            if line.startswith(DEDUPLICATED) and line in self._lines:
                continue
            self._lines.append(line)

    def pending(self) -> list[str]:
        """Returns the lines after the cursor."""
        return self._lines[self._cursor :]

    def advance(self, n: int):
        """Moves the cursor past `n` pending lines."""
        self._cursor += n

    def clear(self):
        """Drops every line and returns the cursor to 0."""
        self._lines.clear()
        self._cursor = 0
