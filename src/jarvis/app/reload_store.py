import os
from pathlib import Path

from loguru import logger

from jarvis.app.reload_state import ReloadState


class ReloadStore:
    """The reload file: one `ReloadState` handed from a process to its successor."""

    def __init__(self, path: Path):
        self._path = path

    def save(self, state: ReloadState):
        """Writes `state` to the reload file in one atomic replace."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(state.model_dump_json())
        os.replace(temporary, self._path)

    def take(self, now: float, max_age_s: float) -> ReloadState | None:
        """Reads and removes the reload file.

        Returns:
            The saved state, or None when the file is absent, unreadable, or saved more than
            `max_age_s` seconds before `now`; an unreadable file is logged.
        """
        if not self._path.exists():
            return None
        try:
            state = ReloadState.model_validate_json(self._path.read_text())
        except (OSError, ValueError) as error:
            logger.warning("Reload file {} is unreadable: {}", self._path, error)
            state = None
        self._path.unlink(missing_ok=True)
        return state if state is not None and now - state.saved_ts <= max_age_s else None
