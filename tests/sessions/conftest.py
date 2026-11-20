import json
import os
import subprocess
from pathlib import Path

import pytest

from jarvis.contracts.records import ClaudeSession


def entry(**changes: object) -> dict[str, object]:
    base = {
        "pid": os.getpid(),
        "sessionId": "025775a3-0000-4000-8000-000000000001",
        "cwd": "/work/jarvis",
        "kind": "interactive",
        "entrypoint": "cli",
        "status": "idle",
        "name": "s1-60",
        "version": "2.1.329",
        "peerProtocol": 1,
        "procStart": own_proc_start(),
        "messagingSocketPath": "/tmp/s.sock",
    }
    return base | changes


def own_proc_start() -> str:
    return subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(os.getpid())],
        capture_output=True,
        text=True,
        env={**os.environ, "TZ": "UTC"},
    ).stdout.strip()


def write_entry(directory: Path, name: str, data: dict[str, object]) -> None:
    (directory / name).write_text(json.dumps(data))


@pytest.fixture
def session() -> ClaudeSession:
    return ClaudeSession(
        session_id="025775a3-0000-4000-8000-000000000001",
        name="s1-60",
        cwd="/work/my.project",
        status="idle",
        waiting_for=None,
        pid=1,
        socket_path=None,
    )
