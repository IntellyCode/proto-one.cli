import os
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from loguru import logger


def read_replies(process: subprocess.Popen, output: str, n: int, deadline: float) -> str:
    while output.count("Jarvis: ") < n and time.monotonic() < deadline:
        output += process.stdout.read() or ""
        time.sleep(0.1)
    return output


@pytest.mark.sdk
def test_text_mode_answers_remembers_and_runs_the_end_jobs(tmp_path: Path):
    started = time.monotonic()
    process = subprocess.Popen(
        ["uv", "run", "jarvis", "--text", "--no-heartbeat", "--data-dir", str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    os.set_blocking(process.stdout.fileno(), False)
    output = ""
    lines = ["What time is it?", "Please remember that Knight wrote in 1921."]
    for n, line in enumerate(lines, start=1):
        process.stdin.write(f"{line}\r")
        process.stdin.flush()
        output = read_replies(process, output, n, time.monotonic() + 120)
    process.stdin.close()
    output += process.communicate(timeout=300)[0]
    logger.info("Live text mode: {:.1f} s, output {!r}", time.monotonic() - started, output)
    with sqlite3.connect(tmp_path / "jarvis.db") as connection:
        conversations = connection.execute(
            "SELECT ingested_ts, captured_ts FROM conversations"
        ).fetchall()
        notes = connection.execute("SELECT text FROM memories WHERE kind = 'note'").fetchall()
    assert process.returncode == 0
    assert "Jarvis: " in output
    assert len(conversations) == 1
    assert None not in conversations[0]
    assert len(notes) == 1
