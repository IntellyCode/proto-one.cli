"""The owner's Mac is out of reach here: a boundary that a test leaves unplayed refuses.

A test plays a boundary by replacing it (`OsaRunner.run`, a fake framework passed in). `node` may
start, which runs the apps' own scripts over a fake app, and so may a stand-in program the test
wrote in its own temporary folder.
"""

import os
import subprocess
from contextlib import contextmanager

import AppKit
import ApplicationServices
import EventKit
import Foundation
import pytest
import Quartz

PROGRAMS = {"node"}
"""The installed programs a test may start."""

FRAMEWORKS = (
    (EventKit, "EKEventStore"),  # calendars and reminders
    (Foundation, "NSFileManager"),  # the Trash
    (AppKit, "NSFileManager"),
    (AppKit, "NSPasteboard"),
    (AppKit, "NSWorkspace"),
    (AppKit, "NSRunningApplication"),
    (Quartz, "CGEventPost"),  # keys and scrolling
    (Quartz, "CGWindowListCopyWindowInfo"),  # the screen
    (Quartz, "CGWindowListCreateImage"),
    (ApplicationServices, "AXUIElementCreateApplication"),  # other apps' windows
    (ApplicationServices, "AXUIElementCreateSystemWide"),
    (ApplicationServices, "AXIsProcessTrusted"),
)


class ReachedTheMac(BaseException):
    """A test reached the real Mac; it passes through the tools' own error handling."""


class Refused:
    """Stands where a framework's class or function stood, and refuses every use."""

    def __init__(self, name: str, reached: list[str]):
        self._name = name
        self._reached = reached

    def __call__(self, *args, **kwargs):
        """Records the reach and refuses it."""
        self._reached.append(self._name)
        raise ReachedTheMac(self._name)

    def __getattr__(self, attribute: str):
        return Refused(f"{self._name}.{attribute}", self._reached)


@pytest.fixture(autouse=True)
def out_of_reach(monkeypatch, tmp_path_factory):
    """Refuses `osascript`, `open` and every other program, and the frameworks that act."""
    scratch = str(tmp_path_factory.getbasetemp())
    reached: list[str] = []
    popen = subprocess.Popen.__init__

    def start(self, args, *rest, **kwargs):
        program = str(args if isinstance(args, str | bytes | os.PathLike) else args[0])
        if os.path.basename(program) not in PROGRAMS and not program.startswith(scratch):
            Refused(os.path.basename(program), reached)()
        popen(self, args, *rest, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", start)
    for module, name in FRAMEWORKS:
        monkeypatch.setattr(module, name, Refused(name, reached))
    yield reached
    assert reached == [], "the test reached the real Mac"


@pytest.fixture
def refuses(out_of_reach):
    """Returns a context that expects the boundary `name` to refuse."""

    @contextmanager
    def expect(name: str):
        with pytest.raises(ReachedTheMac, match=name):
            yield
        out_of_reach.remove(name)

    return expect
