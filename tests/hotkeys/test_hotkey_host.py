import subprocess
import sys

from jarvis.hotkeys.hotkey_host import answer, register_all, status_name

IMPORT = (
    "import resource, sys, jarvis.hotkeys.hotkey_host\n"
    "print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6)\n"
    "print(' '.join(sys.modules))\n"
)
HEAVY = ("AppKit", "objc", "pydantic", "numpy", "loguru", "jarvis.bus", "jarvis.contracts")


class FakeCarbon:
    """Answers each registration with the next status of a list."""

    def __init__(self, statuses: list[int]):
        self.statuses = statuses
        self.calls: list[tuple[int, int, int]] = []

    def register(self, index: int, modifiers: int, code: int) -> int:
        """Records the call and returns its status."""
        self.calls.append((index, modifiers, code))
        return self.statuses[index]


def test_the_host_imports_ctypes_and_the_standard_library_only():
    result = subprocess.run(
        [sys.executable, "-c", IMPORT], capture_output=True, text=True, check=True
    )
    rss, modules = result.stdout.splitlines()
    names = modules.split()
    assert float(rss) < 30
    assert [name for name in names if name.split(".")[0] in HEAVY or name.startswith(HEAVY)] == []


def test_register_all_names_each_key_with_its_status():
    carbon = FakeCarbon([0, -9878])
    lines = register_all(carbon, ["interrupt", "mute"], [(0x900, 50), (0x1100, 46)])
    assert lines == ["interrupt noErr", "mute eventHotKeyExistsErr"]
    assert carbon.calls == [(0, 0x900, 50), (1, 0x1100, 46)]


def test_an_unknown_status_prints_as_a_number():
    assert status_name(-50) == "-50"


class FakeTap:
    """Stands in for KeyTap: asks or not, and starts or not."""

    def __init__(self, prompts: bool, starts: bool):
        self.prompts = prompts
        self.starts = starts
        self.restarts = 0

    def granted(self) -> bool:
        """Returns whether Input Monitoring is granted: the prompt did not appear."""
        return not self.prompts

    def restart(self, on_event) -> bool:
        """Counts the recreation and returns whether the tap exists."""
        self.restarts += 1
        return self.starts

    def request_access(self) -> bool:
        """Returns whether the prompt appeared."""
        return self.prompts

    def start(self, on_event) -> bool:
        """Returns whether the tap exists."""
        return self.starts


class FakeChannel:
    """Records the events a helper reports."""

    def __init__(self):
        self.events: list[dict] = []

    def event(self, **payload) -> None:
        """Records the event."""
        self.events.append(payload)


def test_a_tap_request_reports_the_prompt_and_the_tap():
    channel = FakeChannel()
    missing, granted = FakeTap(True, False), FakeTap(False, True)
    answer({"tap": "request"}, missing, channel)
    answer({"tap": "request"}, granted, channel)
    assert channel.events == [
        {"access": {"tap": "off", "prompted": True, "granted": False}},
        {"access": {"tap": "on", "prompted": False, "granted": True}},
    ]
    assert (missing.restarts, granted.restarts) == (0, 1)


def test_a_request_after_the_grant_recreates_the_tap_without_a_prompt():
    channel = FakeChannel()
    tap = FakeTap(False, True)
    answer({"tap": "request"}, tap, channel)
    assert tap.restarts == 1
    assert channel.events == [{"access": {"tap": "on", "prompted": False, "granted": True}}]


def test_another_command_is_ignored():
    channel = FakeChannel()
    answer({"other": 1}, FakeTap(True, True), channel)
    assert channel.events == []
