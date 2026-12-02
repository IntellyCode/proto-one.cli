import shutil
import uuid
from pathlib import Path

from claude_agent_sdk._internal.sessions import _canonicalize_path, _find_project_dir
from loguru import logger


class SessionFiles:
    """The Claude Code session transcripts of one working folder.

    Claude Code stores the sessions of a working folder `cwd` in its project folder,
    `<config dir>/projects/<sanitized cwd>/`, as `<session id>.jsonl` with a sibling folder
    `<session id>/` when the session wrote one. `delete(session_id)` removes that session's
    file and folder and logs one DEBUG line per removal; `has(session_id)` tells whether the
    transcript file exists; `clear(keep)` removes every session
    transcript of the project folder except session `keep`. Only names that are UUIDs inside
    the project folder are removed, and both calls act on the project folder when it exists.
    """

    def __init__(self, cwd: Path):
        self._cwd = cwd

    def has(self, session_id: str) -> bool:
        """Returns whether the project folder holds the transcript of session `session_id`."""
        folder = self._folder()
        return folder is not None and (folder / f"{session_id}.jsonl").is_file()

    def delete(self, session_id: str):
        """Deletes the transcript of session `session_id`."""
        folder = self._folder()
        if folder is None or not _is_uuid(session_id):
            return
        removed = [_remove(path) for path in (folder / f"{session_id}.jsonl", folder / session_id)]
        if any(removed):
            logger.debug("Session transcript deleted: session={}", session_id)

    def clear(self, keep: str | None = None):
        """Deletes every session transcript of the project folder except session `keep`."""
        folder = self._folder()
        if folder is None:
            return
        ids = {path.name.removesuffix(".jsonl") for path in folder.iterdir()}
        for session_id in sorted(ids - {keep}):
            self.delete(session_id)

    def _folder(self) -> Path | None:
        return _find_project_dir(_canonicalize_path(str(self._cwd)))


def _is_uuid(name: str) -> bool:
    try:
        return str(uuid.UUID(name)) == name
    except ValueError:
        return False


def _remove(path: Path) -> bool:
    if path.is_symlink() or path.is_file():
        path.unlink()
        return True
    if path.is_dir():
        shutil.rmtree(path)
        return True
    return False
