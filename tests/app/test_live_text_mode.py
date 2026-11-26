import os
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from loguru import logger


def assistant_turns(database: Path) -> int:
    if not database.exists():
        return 0
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=1)
    try:
        return connection.execute(
            "SELECT count(*) FROM turns WHERE speaker = 'assistant'"
        ).fetchone()[0]
    finally:
        connection.close()


def read_replies(
    database: Path, process: subprocess.Popen, output: str, n: int, deadline: float
) -> str:
    while time.monotonic() < deadline:
        try:
            chunk = os.read(process.stdout.fileno(), 65536)
        except BlockingIOError:
            chunk = b""
        output += chunk.decode()
        try:
            answered = assistant_turns(database)
        except sqlite3.OperationalError:
            answered = 0
        if answered >= n:
            break
        time.sleep(0.1)
    return output


@pytest.mark.sdk
def test_text_mode_answers_a_typed_question_and_ends_the_conversation(tmp_path: Path):
    started = time.monotonic()
    process = subprocess.Popen(
        ["uv", "run", "jarvis", "--text", "--data-dir", str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    os.set_blocking(process.stdout.fileno(), False)
    process.stdin.write("Hi, I'm Alex. What time is it?\r")
    process.stdin.flush()
    output = read_replies(tmp_path / "jarvis.db", process, "", 1, time.monotonic() + 120)
    output += process.communicate(input="", timeout=60)[0]
    logger.info("Live text mode: {:.1f} s, output {!r}", time.monotonic() - started, output)
    with sqlite3.connect(tmp_path / "jarvis.db") as connection:
        conversations = connection.execute("SELECT ended_ts FROM conversations").fetchall()
    assert process.returncode == 0
    assert "Jarvis: " in output
    assert len(conversations) == 1
    assert conversations[0][0] is not None
