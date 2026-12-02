import queue
import subprocess
import sys
import time
from pathlib import Path

import pytest
from loguru import logger

from jarvis.helpers import helper_process
from jarvis.helpers.helper_error import HelperError
from jarvis.helpers.helper_process import HelperProcess

COMMAND = [sys.executable, "-m", "tests.fakes.stand_in_helper"]


def gone(pid: int) -> bool:
    """Reports whether process `pid` has ended; a zombie awaiting its parent counts as ended."""
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return not state or state.startswith("Z")


class Run:
    """A `HelperProcess` over the stand-in that records its callbacks in order."""

    def __init__(self, tmp_path: Path, act: str, wake: bool = False, **spec):
        self.seen: queue.Queue = queue.Queue()
        self.process = HelperProcess(
            "stand-in",
            COMMAND,
            {"plan": [act], "counter": str(tmp_path / "counter"), **spec},
            wake,
            lambda payload: self.seen.put(("ready", payload)),
            lambda payload: self.seen.put(("event", payload)),
            lambda: self.seen.put(("wake", None)),
            lambda code: self.seen.put(("exit", code)),
        )

    def next(self):
        """Returns the next recorded callback."""
        return self.seen.get(timeout=5)

    def pids(self, tmp_path: Path) -> list[int]:
        """Returns the pid of each run."""
        return [int(line) for line in (tmp_path / "counter").read_text().split()]


def test_start_returns_after_ready_and_events_follow(tmp_path):
    run = Run(tmp_path, "events", events=[{"n": 1}, {"n": 2}], ready={"mode": "x"})
    run.process.start()
    try:
        assert run.next() == ("ready", {"run": 1, "pid": run.process.pid, "mode": "x"})
        assert run.next() == ("event", {"n": 1})
        assert run.next() == ("event", {"n": 2})
    finally:
        run.process.close()


def test_a_wake_byte_calls_on_wake(tmp_path):
    run = Run(tmp_path, "wake", wake=True)
    run.process.start()
    try:
        assert run.next()[0] == "ready"
        assert run.next() == ("wake", None)
    finally:
        run.process.close()


@pytest.mark.parametrize(("act", "text"), [("failed", "boom"), ("early", "code 2")])
def test_a_helper_that_cannot_start_raises_and_leaves_no_child(tmp_path, act, text):
    run = Run(tmp_path, act)
    with pytest.raises(HelperError, match=text):
        run.process.start()
    assert gone(run.pids(tmp_path)[0])


def test_a_helper_that_misses_ready_s_is_killed(tmp_path, monkeypatch):
    monkeypatch.setattr(helper_process, "READY_S", 0.5)
    run = Run(tmp_path, "slow")
    with pytest.raises(HelperError, match="did not report ready"):
        run.process.start()
    assert gone(run.process.pid)


def test_an_exit_calls_on_exit_with_the_code(tmp_path):
    run = Run(tmp_path, "exit3")
    run.process.start()
    try:
        assert run.next()[0] == "ready"
        assert run.next() == ("exit", 3)
    finally:
        run.process.close()


def test_close_ends_the_child_and_the_reader_thread(tmp_path):
    run = Run(tmp_path, "events")
    run.process.start()
    pid = run.process.pid
    run.next()
    thread = run.process._thread
    run.process.close()
    assert gone(pid)
    assert not thread.is_alive()
    assert run.seen.empty()
    run.process.close()


def test_stderr_and_prints_land_in_the_debug_log_and_the_protocol_stays_clean(tmp_path):
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="DEBUG")
    run = Run(tmp_path, "print")
    run.process.start()
    try:
        assert run.next()[0] == "ready"
    finally:
        run.process.close()
        deadline = time.monotonic() + 5
        while not any("library noise" in line for line in lines) and time.monotonic() < deadline:
            time.sleep(0.01)
        logger.remove(sink)
    assert any("library noise" in line for line in lines)


def test_each_stderr_line_of_the_child_is_logged_at_debug(tmp_path):
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="DEBUG")
    run = Run(tmp_path, "events", events=[{"n": 1}])
    run.process.start()
    pid = run.process.pid
    run.process.close()
    try:
        deadline = time.monotonic() + 5
        while not any("Helper stderr" in line for line in lines) and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        logger.remove(sink)
    stderr = [line for line in lines if line.startswith("Helper stderr:")]
    assert stderr == [f"Helper stderr: helper=stand-in pid={pid} line='closed'"]
