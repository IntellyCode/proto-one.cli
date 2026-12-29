import json
import re
from collections.abc import Iterable
from pathlib import Path

from loguru import logger
from pydantic import ValidationError

from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.process_check import ProcessCheck
from jarvis.sessions.registry_entry import RegistryEntry
from jarvis.sessions.session_format_error import SessionFormatError

_KINDS = ("interactive", "bg")
_ENTRY_NAME = re.compile(r"\d+\.json")


class SessionRegistry:
    """The owner's live Claude Code sessions, read from the registry folder.

    A session counts as the owner's when its entrypoint names a Claude Code client such as the
    terminal CLI or an editor extension; every entrypoint that starts with `sdk-` is an Agent SDK
    launch, Jarvis's own sessions included.
    """

    def __init__(self, registry_dir: Path, check: ProcessCheck) -> None:
        self._dir = registry_dir
        self._check = check
        self._statuses: set[str] = set()
        self._seen: dict[str, str] = {}
        self.faults: list[SessionFormatError] = []

    async def list(self) -> list[ClaudeSession]:
        """Reads the registry.

        Returns:
            The owner's sessions (an entrypoint other than `sdk-*`, kind `interactive` or
            `bg`, process alive), newest first. An entry file that departs from the schema is
            skipped and listed in `faults`.
        """
        self.faults = []
        entries = [self._read(path) for path in sorted(self._dir.glob("*.json"))]
        entries = [
            e
            for e in entries
            if e is not None and not e.entrypoint.startswith("sdk-") and e.kind in _KINDS
        ]
        for status in {e.status for e in entries} - self._statuses - {"idle", "busy", "waiting"}:
            logger.debug("Registry status counts as working: status={!r}", status)
        self._statuses |= {e.status for e in entries}
        live = [e for e in entries if await self._check.alive(e.pid, e.proc_start)]
        self._log_changes(live)
        live.sort(key=lambda e: e.started, reverse=True)
        return [self._session(e) for e in live]

    def path(self, session: ClaudeSession) -> Path:
        """The registry entry file of `session`."""
        return self._dir / f"{session.pid}.json"

    async def find(self, ref: str) -> ClaudeSession:
        """Finds one session.

        Args:
            ref: The full session id, its first 8 characters, or the session name.

        Returns:
            The matching session.

        Raises:
            LookupError: No session matches; the message lists the known names.
        """
        sessions = await self.list()
        for session in sessions:
            if ref in (session.session_id, session.short_id, session.name):
                return session
        known = ", ".join(s.name for s in sessions) or "none"
        raise LookupError(f"No session matches {ref!r}; the open sessions are: {known}")

    def _log_changes(self, live: Iterable[RegistryEntry]) -> None:
        current = {e.session_id: e.status for e in live}
        for session_id, status in current.items():
            if self._seen.get(session_id) != status:
                logger.debug(
                    "Session status: session={} status={} was={}",
                    session_id,
                    status,
                    self._seen.get(session_id),
                )
        for session_id in self._seen.keys() - current.keys():
            logger.debug("Session gone: session={}", session_id)
        self._seen = current

    def _read(self, path: Path) -> RegistryEntry | None:
        if not _ENTRY_NAME.fullmatch(path.name):
            return None
        try:
            return RegistryEntry.model_validate(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except json.JSONDecodeError as exc:
            self.faults.append(SessionFormatError(path, f"invalid JSON ({exc.msg})"))
        except ValidationError as exc:
            self.faults.append(SessionFormatError.from_validation(path, exc))
        return None

    def _session(self, entry: RegistryEntry) -> ClaudeSession:
        return ClaudeSession(
            session_id=entry.session_id,
            name=entry.name or entry.session_id[:8],
            cwd=entry.cwd,
            status=entry.status,
            waiting_for=entry.waiting_for,
            pid=entry.pid,
            socket_path=entry.socket_path,
            status_updated_at=entry.status_updated_at,
        )
