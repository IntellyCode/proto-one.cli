from pathlib import Path


class Skills:
    """The owner's skills: the `skills` folder of his Claude Code plugin root `owner_root`.

    `plugins` lists the plugin root a session loads.
    """

    def __init__(self, owner_root: Path | None):
        self._owner_root = owner_root

    def plugins(self) -> list[Path]:
        """Returns the owner's plugin root when it exists."""
        if self._owner_root is not None and self._owner_root.is_dir():
            return [self._owner_root]
        return []
