import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from loguru import logger

from jarvis.helpers import helper as helper_module
from jarvis.helpers.helper import Helper
from jarvis.helpers.helper_error import HelperError
from tests.helpers.test_helper_process import gone

ROOT = Path(__file__).parents[2]
MODULE = "tests.fakes.stand_in_helper"


class Rig:
    """A `Helper` over the stand-in with its callbacks recorded."""

    def __init__(self, tmp_path: Path, plan: list[str], **spec):
        self.counter = tmp_path / "counter"
        self.readies: list[dict] = []
        self.events: list[dict] = []
        self.failures: list[str] = []
        self.second_ready = threading.Event()
        self.failed = threading.Event()
        self.helper = Helper(
            "stand-in",
            MODULE,
            {"plan": plan, "counter": str(self.counter), **spec},
            tmp_path / "helper.log",
            self.on_ready,
            self.on_failed,
            self.events.append,
        )

    def on_ready(self, payload):
        """Records a ready payload."""
        self.readies.append(payload)
        if len(self.readies) == 2:
            self.second_ready.set()

    def on_failed(self, text):
        """Records a failure text."""
        self.failures.append(text)
        self.failed.set()

    def pids(self) -> list[int]:
        """Returns the pid of each run."""
        return [int(line) for line in self.counter.read_text().split()]


@pytest.fixture
def errors():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="ERROR")
    yield lines
    logger.remove(sink)


def test_start_reports_ready_and_close_leaves_no_child(tmp_path):
    rig = Rig(tmp_path, ["events"], events=[{"n": 1}])
    rig.helper.start()
    rig.helper.close()
    assert [ready["run"] for ready in rig.readies] == [1]
    assert all(gone(pid) for pid in rig.pids())
    rig.helper.close()


def test_a_failing_first_start_raises(tmp_path):
    rig = Rig(tmp_path, ["failed"])
    with pytest.raises(HelperError, match="boom"):
        rig.helper.start()
    assert rig.failures == []


def test_a_crash_restarts_the_helper_and_events_come_from_the_new_run(tmp_path):
    rig = Rig(tmp_path, ["crash", "events"], events=[{"n": 1}])
    rig.helper.start()
    try:
        assert rig.second_ready.wait(5)
        assert [ready["run"] for ready in rig.readies] == [1, 2]
        assert rig.failures == []
    finally:
        rig.helper.close()
    assert all(gone(pid) for pid in rig.pids())


def test_the_third_exit_within_the_window_stops_the_helper(tmp_path, errors):
    rig = Rig(tmp_path, ["crash"])
    rig.helper.start()
    assert rig.failed.wait(10)
    rig.helper.close()
    assert len(rig.pids()) == 3
    assert len(rig.failures) == 1
    assert rig.helper.failed
    assert any("stopped after 3 exits within 60 s" in line for line in errors)


def test_a_restart_that_fails_counts_as_an_exit(tmp_path):
    rig = Rig(tmp_path, ["crash", "early"])
    rig.helper.start()
    assert rig.failed.wait(10)
    rig.helper.close()
    assert len(rig.pids()) == 3
    assert "restart failed" in rig.failures[0]


def test_exits_spread_past_the_window_restart_each_time(tmp_path, monkeypatch):
    now = [0.0]

    def monotonic() -> float:
        now[0] += 61.0
        return now[0]

    monkeypatch.setattr(helper_module, "time", SimpleNamespace(monotonic=monotonic))
    rig = Rig(tmp_path, ["crash", "crash", "crash", "events"])
    rig.helper.start()
    try:
        deadline = time.monotonic() + 10
        while len(rig.pids()) < 4 and time.monotonic() < deadline:
            threading.Event().wait(0.05)
        assert len(rig.pids()) == 4
        assert rig.failures == []
    finally:
        rig.helper.close()


def test_close_during_a_restart_leaves_no_child(tmp_path, monkeypatch):
    from jarvis.helpers import helper_process

    monkeypatch.setattr(helper_process, "READY_S", 1.0)
    rig = Rig(tmp_path, ["crash", "slow"])
    rig.helper.start()
    rig.helper.close()
    assert all(gone(pid) for pid in rig.pids())


def test_a_process_that_replaces_itself_ends_its_helpers(tmp_path):
    script = tmp_path / "parent.py"
    script.write_text(
        "import os, sys\n"
        "from jarvis.helpers.helper import Helper\n"
        "counter = sys.argv[1]\n"
        f"helper = Helper('stand-in', {MODULE!r}, {{'plan': ['events'], 'counter': counter}},\n"
        "    __import__('pathlib').Path(counter + '.log'), lambda p: None, lambda t: None)\n"
        "helper.start()\n"
        "print(os.getpid(), flush=True)\n"
        "os.execv(sys.executable, [sys.executable, '-c', 'import time; time.sleep(30)'])\n"
    )
    counter = tmp_path / "counter"
    parent = subprocess.Popen(
        [sys.executable, str(script), str(counter)], cwd=ROOT, stdout=subprocess.PIPE, text=True
    )
    try:
        parent.stdout.readline()
        (pid,) = [int(line) for line in counter.read_text().split()]
        deadline = time.monotonic() + 3
        while not gone(pid) and time.monotonic() < deadline:
            threading.Event().wait(0.05)
        assert gone(pid)
    finally:
        parent.kill()
        parent.wait()
        parent.stdout.close()
