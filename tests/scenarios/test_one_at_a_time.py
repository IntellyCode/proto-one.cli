"""One Jarvis program at a time on one data folder, held by a lock of the operating system."""

import errno
import fcntl
import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from loguru import logger

from jarvis import app as application
from jarvis import cli
from jarvis.app.instance_lock import InstanceLock
from jarvis.machine.machine import Machine

MODES = {"voice": [], "text": ["--text"], "transcription": ["--transcription"]}

HOLDER = """
import os, subprocess, sys
from pathlib import Path
from jarvis.app.instance_lock import InstanceLock

lock = InstanceLock(Path(sys.argv[1]))
if sys.argv[3] == "reloaded":
    print("replaced", flush=True)
    sys.stdin.readline()
print(lock.acquire(sys.argv[2]) or "held", flush=True)
if sys.argv[3] == "parent":
    subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"])
    print("spawned", flush=True)
line = sys.stdin.readline()
if line == "reload\\n":
    again = [sys.executable, "-c", sys.argv[4], *sys.argv[1:3], "reloaded"]
    os.execve(sys.executable, again, lock.hand_over())
sys.stdin.read()
"""


class Holder:
    """A second process that holds the lock of `data_dir` in `mode`."""

    def __init__(self, data_dir: Path, mode: str, role: str = "plain"):
        code = textwrap.dedent(HOLDER)
        self.process = subprocess.Popen(
            [sys.executable, "-c", code, str(data_dir), mode, role, code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
        assert self.line() == "held"

    def line(self) -> str:
        """Its next line."""
        return self.process.stdout.readline().decode().strip()

    def tell(self, text: str):
        """Sends it a line."""
        self.process.stdin.write(f"{text}\n".encode())

    def kill(self):
        """Ends it without a chance to clean up."""
        self.process.kill()
        self.process.wait()

    def end(self):
        """Kills it and closes the pipes."""
        self.kill()
        self.process.stdin.close()
        self.process.stdout.close()


@pytest.fixture
def holder():
    held = []

    def start(*args) -> Holder:
        held.append(Holder(*args))
        return held[-1]

    yield start
    for each in held:
        each.end()


@pytest.fixture
def started(monkeypatch, tmp_path) -> list[str]:
    """`jarvis` with stand-in programs and checks; holds the modes that ran."""
    runs: list[str] = []

    class Program:
        def __init__(self, mode: str):
            self.mode = mode

        async def run(self) -> int:
            runs.append(self.mode)
            return 0

    class Checks:
        def check(self, config, mode, machine):
            return []

        def warnings(self, config):
            return []

    monkeypatch.setattr(application, "JarvisApp", lambda config, mode, machine: Program(mode))
    monkeypatch.setattr(cli, "TranscriptionApp", lambda config, machine: Program("transcription"))
    monkeypatch.setattr(cli, "Preflight", Checks)
    monkeypatch.setattr(cli, "LOCAL", tmp_path / "absent.yaml")
    monkeypatch.setattr(cli, "this_machine", lambda config: Machine())
    yield runs
    logger.remove()


def start(data_dir: Path, mode: str) -> int:
    return cli.main(["--data-dir", str(data_dir), *MODES[mode]])


@pytest.mark.parametrize("second", MODES)
@pytest.mark.parametrize("first", MODES)
def test_a_second_program_is_refused_until_the_first_is_gone(
    holder, started, tmp_path, capsys, first, second
):
    data = tmp_path / "data"
    other = holder(data, first)

    assert start(data, second) == 1
    assert capsys.readouterr().err == (
        f"jarvis: Jarvis already runs on {data.resolve()} in {first} mode "
        f"(process {other.process.pid}); quit it first\n"
    )
    assert started == []
    other.kill()

    assert start(data, second) == 0
    assert started == [second]


def test_two_data_folders_hold_two_programs(holder, started, tmp_path):
    holder(tmp_path / "data", "voice")

    assert start(tmp_path / "scratch", "text") == 0


def test_a_program_that_ran_to_its_end_leaves_the_folder_free(started, tmp_path):
    assert start(tmp_path / "data", "voice") == 0
    assert start(tmp_path / "data", "text") == 0


def test_a_lock_file_left_behind_by_anything_leaves_the_folder_free(started, tmp_path):
    lock = tmp_path / "data" / "run" / "instance.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("voice 1")
    os.utime(lock, (0, 0))

    assert start(tmp_path / "data", "voice") == 0


def test_a_stopped_program_keeps_the_folder(holder, started, tmp_path):
    other = holder(tmp_path / "data", "voice")
    other.process.send_signal(signal.SIGSTOP)

    assert start(tmp_path / "data", "voice") == 1


def test_a_child_of_a_killed_program_leaves_the_folder_free(holder, started, tmp_path):
    other = holder(tmp_path / "data", "voice", "parent")
    assert other.line() == "spawned"
    other.kill()

    assert start(tmp_path / "data", "voice") == 0


def test_a_reload_keeps_the_folder_across_the_replaced_process(holder, started, tmp_path):
    other = holder(tmp_path / "data", "voice")
    other.tell("reload")
    assert other.line() == "replaced"

    assert start(tmp_path / "data", "text") == 1

    other.tell("go on")
    assert other.line() == "held"
    assert start(tmp_path / "data", "text") == 1


def test_jarvis_hands_the_lock_to_the_process_that_replaces_it(monkeypatch, started, tmp_path):
    handed = []

    class Reloading:
        def __init__(self, config, mode, machine):
            pass

        async def run(self) -> int:
            return cli.RELOAD_CODE

    def execve(path, argv, env):
        handed.append(os.get_inheritable(int(env["JARVIS_LOCK_FD"])))

    monkeypatch.setattr(application, "JarvisApp", Reloading)
    monkeypatch.setattr(cli.os, "execve", execve)

    start(tmp_path / "data", "voice")

    assert handed == [True]


def test_a_new_data_folder_after_a_reload_frees_the_old_one(monkeypatch, tmp_path):
    before = InstanceLock(tmp_path / "old")
    assert before.acquire("voice") is None
    monkeypatch.setenv("JARVIS_LOCK_FD", before.hand_over()["JARVIS_LOCK_FD"])

    after = InstanceLock(tmp_path / "new")
    assert after.acquire("voice") is None

    assert InstanceLock(tmp_path / "old").acquire("text") is None
    assert "JARVIS_LOCK_FD" not in os.environ


def test_a_system_without_the_lock_starts_jarvis(monkeypatch, started, tmp_path):
    monkeypatch.setitem(sys.modules, "fcntl", None)

    assert start(tmp_path / "data", "voice") == 0


def test_a_disk_without_the_lock_starts_jarvis(monkeypatch, started, tmp_path):
    def unsupported(fd, operation):
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(fcntl, "flock", unsupported)

    assert start(tmp_path / "data", "voice") == 0
    assert started == ["voice"]


def test_init_takes_no_lock(holder, started, tmp_path, capsys):
    data = tmp_path / "data"
    holder(data, "voice")

    assert cli.main(["--data-dir", str(data), "init", "--claude-md", str(tmp_path / "C.md")]) == 0
