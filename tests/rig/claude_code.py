"""One of the owner's Claude Code sessions, as the files Claude Code writes."""

import json
import os
import re
import subprocess
import uuid
from pathlib import Path


class ClaudeCodeSession:
    """A live session in the registry and its transcript; `status` and `reply` move it on."""

    def __init__(self, registry_dir: Path, projects_dir: Path, name: str = "builder"):
        self.name = name
        self.sid = str(uuid.uuid4())
        cwd = f"/tmp/{name}"
        self._entry = registry_dir / f"{os.getpid()}.json"
        self._transcript = projects_dir / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{self.sid}.jsonl"
        self._transcript.parent.mkdir(parents=True, exist_ok=True)
        started = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(os.getpid())],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "TZ": "UTC"},
        ).stdout.strip()
        self._fields = {
            "pid": os.getpid(),
            "sessionId": self.sid,
            "name": name,
            "cwd": cwd,
            "kind": "interactive",
            "entrypoint": "cli",
            "version": "1.0.0",
            "peerProtocol": 1,
            "procStart": started,
        }
        self._line("user", "Build it.")
        self.status("busy")

    def status(self, status: str):
        """Writes the registry entry with `status`."""
        self._entry.write_text(json.dumps({**self._fields, "status": status}))

    def finish(self, report: str):
        """Replies with `report` and turns idle."""
        self._line("assistant", [{"type": "text", "text": report}])
        self.status("idle")

    def _line(self, kind: str, content):
        line = {"type": kind, "uuid": str(uuid.uuid4()), "message": {"content": content}}
        with self._transcript.open("a") as file:
            file.write(json.dumps(line) + "\n")
