import json
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from jarvis.sessions.recent_session import RecentSession


class SessionIndex:
    """Lists the sessions Claude Code stores under its projects folder, newest first."""

    def __init__(self, projects_dir: Path) -> None:
        self._dir = projects_dir

    def recent(self, folder: str | None, count: int) -> list[RecentSession]:
        """Returns up to `count` interactive sessions by file modification time, newest first.

        A session counts when its transcript entries carry the entrypoint of a Claude Code client,
        such as `cli` or `claude-vscode`; every entrypoint that starts with `sdk-` is an Agent SDK
        launch, Jarvis's own sessions included. Files are read in order until `count` sessions
        are found.

        `folder` is the absolute path of a project folder and limits the list to its sessions;
        None lists every project. A transcript line that fails to parse is skipped.
        """
        files = sorted(self._files(folder), key=lambda path: path.stat().st_mtime, reverse=True)
        found: list[RecentSession] = []
        for path in files:
            session = _summary(path)
            if session is not None:
                found.append(session)
                if len(found) == count:
                    break
        return found

    def _files(self, folder: str | None) -> Iterator[Path]:
        if folder is None:
            return self._dir.glob("*/*.jsonl")
        return (self._dir / re.sub(r"[^A-Za-z0-9]", "-", folder)).glob("*.jsonl")


def _summary(path: Path) -> RecentSession | None:
    title = folder = prompt = reply = ""
    interactive = False
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            entrypoint = entry.get("entrypoint")
            interactive = interactive or (
                isinstance(entrypoint, str) and not entrypoint.startswith("sdk-")
            )
            kind = entry.get("type")
            if kind == "ai-title":
                title = entry.get("aiTitle") or title
            elif kind == "last-prompt":
                prompt = entry.get("lastPrompt") or prompt
            folder = entry.get("cwd") or folder
            if kind == "assistant" and not entry.get("isSidechain"):
                reply = _reply(entry) or reply
    if not interactive:
        return None
    return RecentSession(
        session_id=path.stem,
        title=title,
        folder=folder,
        modified=datetime.fromtimestamp(path.stat().st_mtime).astimezone(),
        last_prompt=prompt,
        last_reply=reply,
    )


def _reply(entry: dict) -> str:
    content = (entry.get("message") or {}).get("content")
    if not isinstance(content, list):
        return ""
    blocks = (b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return "\n\n".join(t for t in blocks if isinstance(t, str) and t)
