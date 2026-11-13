from pathlib import Path


class TaskAdmission:
    """Decides the folders and write scope a requested task runs with.

    A `cwd` and every `writes` folder must lie inside the root folder or a trusted folder
    (resolved real paths). A task with `writes` runs as a writing task when
    `claude.permissions` is `auto` and the request came from the owner; every other task runs
    read-only, and `admit` returns the reason line the caller reads.
    """

    def __init__(self, root: Path, trusted: list[Path], auto: bool):
        self._root = root.resolve()
        self._folders = [self._root, *(folder.resolve() for folder in trusted)]
        self._auto = auto

    def admit(
        self, cwd: str | None, writes: list[str], owner: bool
    ) -> tuple[str | None, list[str], str | None]:
        """Returns the task's cwd, its write folders and a line for the caller.

        Args:
            cwd: The absolute folder to work in, or None for the root folder.
            writes: The absolute folders the task may write in.
            owner: Whether the request came from the owner.

        Returns:
            The task's cwd, the folders it may write in, and the line the caller reads when the
            task runs read-only, or None.

        Raises:
            ValueError: A folder lies outside the root folder and the trusted folders.
        """
        requested = ([cwd] if cwd is not None else []) + writes
        outside = [folder for folder in requested if not self._inside(folder)]
        if outside:
            raise ValueError(
                "These folders lie outside your folder and the trusted folders: "
                f"{', '.join(outside)}. Name folders inside them and start the task again."
            )
        if not writes:
            return cwd or str(self._root), [], None
        if not owner:
            return cwd or str(self._root), [], (
                "Writing tasks need the owner's own request; this one runs read-only."
            )
        if not self._auto:
            return cwd or str(self._root), [], (
                "Writing tasks need claude.permissions auto; this one runs read-only."
            )
        return cwd or str(self._root), writes, None

    def _inside(self, folder: str) -> bool:
        """Returns whether `folder` is absolute and resolves inside a permitted folder."""
        path = Path(folder)
        if not path.is_absolute():
            return False
        real = path.resolve()
        return any(real.is_relative_to(root) for root in self._folders)
