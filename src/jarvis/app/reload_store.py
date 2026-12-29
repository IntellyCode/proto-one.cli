import os
from pathlib import Path

from loguru import logger

from jarvis.app.reload_state import ReloadState

MAX_AGE_S = 3600.0


class ReloadStore:
    """The reload file: one `ReloadState` handed from a process to its successor."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def save(self, state: ReloadState) -> None:
        """Writes `state` to the reload file in one atomic replace."""
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(state.model_dump_json())
        os.replace(temporary, self._path)

    def take(self, now: float) -> ReloadState | None:
        """Reads and removes the reload file.

        Returns:
            The saved state, or None when the file is absent, unreadable, or saved more than
            `MAX_AGE_S` (one hour) before `now`; an unreadable file is logged.
        """
        if not self._path.exists():
            return None
        try:
            state = ReloadState.model_validate_json(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            logger.warning("Reload file {} is unreadable: {}", self._path, error)
            state = None
        self._path.unlink(missing_ok=True)
        return state if state is not None and now - state.saved_ts <= MAX_AGE_S else None
