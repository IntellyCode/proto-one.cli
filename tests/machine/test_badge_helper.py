"""The badge helper in a child process, over stand-ins for the Apple modules."""

import sys
import textwrap
from pathlib import Path

from jarvis.helpers.helper_process import HelperProcess

HELPER = """
    import sys, threading, types

    quit_ = threading.Event()

    class App:
        def setActivationPolicy_(self, policy):
            pass

        def run(self):
            quit_.wait()

        def performSelectorOnMainThread_withObject_waitUntilDone_(self, *args):
            quit_.set()

    class Anything(types.ModuleType):
        def __getattr__(self, name):
            return object

    appkit, foundation, objc = Anything("AppKit"), Anything("Foundation"), Anything("objc")
    appkit.NSApplicationActivationPolicyAccessory = 1
    appkit.NSApp = App()
    appkit.NSApplication = types.SimpleNamespace(sharedApplication=lambda: appkit.NSApp)
    timer = types.SimpleNamespace(
        scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_=lambda *a: None
    )
    foundation.NSTimer = timer
    sys.modules.update(AppKit=appkit, Foundation=foundation, objc=objc)

    from jarvis.machine.macos import badge_helper

    class Driver:
        feed = None

        @classmethod
        def alloc(cls):
            return cls()

        def initWithFeed_place_(self, feed, place):
            def read(line, keep=feed.read):
                keep(line)
                print("shows", feed.snapshot().state, file=sys.stderr, flush=True)

            feed.read = read
            return self

    badge_helper.BadgeDriver = Driver
    badge_helper.main()
"""


def test_the_badge_reports_ready_reads_states_and_ends_with_its_pipe(tmp_path: Path):
    exits: list[int] = []
    ready: list[dict] = []
    process = HelperProcess(
        "badge",
        [sys.executable, "-c", textwrap.dedent(HELPER)],
        {"position_file": str(tmp_path / "badge.json")},
        ready.append,
        lambda event: None,
        lambda: None,
        exits.append,
    )
    process.start()
    child = process._process
    process.send({"state": "recording"})
    process.close()

    assert ready == [{}]
    assert child.returncode == 0
