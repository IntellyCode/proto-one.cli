"""These tests leave the owner's Mac alone."""

import subprocess

import pytest

from jarvis.mac.event_store import EventStore
from jarvis.mac.osa_runner import OsaRunner


@pytest.mark.parametrize("program", ["osascript", "open", "screencapture"])
async def test_a_program_that_acts_on_the_mac_refuses(refuses, program):
    with refuses(program):
        await OsaRunner().run(program, "--version")
    with refuses(program):
        subprocess.run([program], check=False)


def test_the_frameworks_that_act_refuse(refuses):
    import AppKit
    import Foundation

    with refuses("EKEventStore.alloc"):
        EventStore()
    with refuses("NSFileManager.defaultManager"):
        Foundation.NSFileManager.defaultManager()
    with refuses("NSPasteboard.generalPasteboard"):
        AppKit.NSPasteboard.generalPasteboard()
