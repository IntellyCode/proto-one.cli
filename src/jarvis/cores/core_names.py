class CoreNames:
    """Numbers the running background tasks as "Core 1", "Core 2", ... for the UI.

    A task takes the lowest free number when `assign` runs and gives it back when `free` runs.
    """

    def __init__(self) -> None:
        self._held: dict[int, str] = {}

    def assign(self, task_id: str) -> str:
        """Returns the name of `task_id`: its number when it holds one, else the lowest free."""
        for number, held in self._held.items():
            if held == task_id:
                return f"Core {number}"
        number = next(n for n in range(1, len(self._held) + 2) if n not in self._held)
        self._held[number] = task_id
        return f"Core {number}"

    def free(self, task_id: str) -> None:
        """Returns the number of `task_id` to the free numbers; a task without one stays as is."""
        self._held = {number: held for number, held in self._held.items() if held != task_id}

    def snapshot(self) -> dict[str, int]:
        """Returns the running tasks with their numbers."""
        return {task_id: number for number, task_id in self._held.items()}

    def restore(self, numbers: dict[str, int]) -> None:
        """Replaces the numbering with `numbers`, a result of `snapshot`."""
        self._held = {number: task_id for task_id, number in numbers.items()}
