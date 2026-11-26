import asyncio
import threading
from pathlib import Path

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts.events.field_focused import FieldFocused
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.contracts.events.owner_typed import OwnerTyped
from jarvis.contracts.events.stop_requested import StopRequested
from jarvis.contracts.events.transcription_changed import TranscriptionChanged
from jarvis.contracts.events.transcription_toggle_requested import TranscriptionToggleRequested
from jarvis.helpers import Helper
from jarvis.hotkeys import GlobalKeys

KEYS = {"interrupt": "option+cmd+grave", "mute": "ctrl+cmd+m"}
READY = {
    "handler": "noErr",
    "keys": {"interrupt": "noErr", "mute": "noErr"},
    "tap": "on",
    "access": "granted",
}


def stand_in(tmp_path: Path, plan: list[str], **extra):
    """Returns a helper factory that runs the stand-in module under GlobalKeys's callbacks."""

    def factory(name, module, spec: dict, **callbacks):
        return Helper(
            name,
            "tests.fakes.stand_in_helper",
            {"plan": plan, "counter": str(tmp_path / "counter"), **extra},
            **callbacks,
        )

    return factory


def keys(tmp_path: Path, bus: EventBus, factory, on_failed=lambda text: None) -> GlobalKeys:
    return GlobalKeys(bus, KEYS, tmp_path / "hotkeys.log", on_failed, factory)


@pytest.fixture
def warnings():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="WARNING")
    yield lines
    logger.remove(sink)


async def test_the_helper_events_publish_a_hotkey_stop_and_a_mute_toggle(tmp_path):
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(StopRequested, MuteToggleRequested)
    factory = stand_in(
        tmp_path, ["events"], ready=READY, events=[{"key": "interrupt"}, {"key": "mute"}]
    )
    global_keys = keys(tmp_path, bus, factory)
    await global_keys.start()
    events = aiter(subscription)
    first = await asyncio.wait_for(anext(events), 5)
    second = await asyncio.wait_for(anext(events), 5)
    await global_keys.close()
    await global_keys.close()
    assert isinstance(first, StopRequested) and first.source == "hotkey"
    assert isinstance(second, MuteToggleRequested)


async def test_the_transcription_key_publishes_a_transcription_toggle(tmp_path):
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(TranscriptionToggleRequested)
    factory = stand_in(tmp_path, ["events"], ready=READY, events=[{"key": "transcribe"}])
    global_keys = keys(tmp_path, bus, factory)
    await global_keys.start()
    toggle = await asyncio.wait_for(anext(aiter(subscription)), 5)
    await global_keys.close()
    assert isinstance(toggle, TranscriptionToggleRequested)


async def test_the_key_tap_events_publish_owner_typing_pasting_and_clicks(tmp_path):
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(OwnerTyped, FieldFocused)
    taps = [{"tap": "typed"}, {"tap": "paste"}, {"tap": "focus"}]
    factory = stand_in(tmp_path, ["events"], ready=READY, events=taps)
    global_keys = keys(tmp_path, bus, factory)
    await global_keys.start()
    events = aiter(subscription)
    seen = [await asyncio.wait_for(anext(events), 5) for _ in taps]
    await global_keys.close()
    assert [(type(event), getattr(event, "paste", None)) for event in seen] == [
        (OwnerTyped, False),
        (OwnerTyped, True),
        (FieldFocused, None),
    ]


class FakeHelper:
    """Stands in for Helper: reports ready with the tap off and records what is sent."""

    def __init__(self, name, module, spec, log_path, on_ready, on_failed, on_event):
        self.on_ready = on_ready
        self.on_event = on_event
        self.sent: list[dict] = []

    def start(self) -> None:
        """Reports ready with the tap off and Input Monitoring missing."""
        self.on_ready({**READY, "tap": "off", "access": "missing"})

    def send(self, command: dict) -> None:
        """Records the command."""
        self.sent.append(command)

    def close(self) -> None:
        """Ends the helper."""


@pytest.fixture
def infos():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    yield lines
    logger.remove(sink)


async def test_a_tap_off_at_ready_is_silent_until_transcription_turns_on(tmp_path, warnings):
    global_keys = keys(tmp_path, EventBus(asyncio.get_running_loop()), FakeHelper)
    await global_keys.start()
    await global_keys.close()
    assert warnings == [] and global_keys._tap_on is False


async def test_transcription_turning_on_with_the_tap_off_requests_input_monitoring(
    tmp_path, warnings, infos
):
    bus = EventBus(asyncio.get_running_loop())
    global_keys = keys(tmp_path, bus, FakeHelper)
    await global_keys.start()
    helper = global_keys._helper
    await asyncio.sleep(0.05)
    bus.publish(TranscriptionChanged(ts=0.0, on=False, source="key"))
    bus.publish(TranscriptionChanged(ts=0.0, on=True, source="key"))
    await asyncio.sleep(0.05)
    helper.on_event({"access": {"tap": "off", "prompted": True, "granted": False}})
    helper.on_event({"access": {"tap": "off", "prompted": False, "granted": False}})
    await global_keys.close()
    assert helper.sent == [{"tap": "request"}]
    assert sum(line.startswith("Input Monitoring requested") for line in infos) == 1
    assert len(warnings) == 1 and warnings[0].startswith("The key tap is off")


async def test_a_granted_tap_stops_the_requests(tmp_path, warnings):
    bus = EventBus(asyncio.get_running_loop())
    global_keys = keys(tmp_path, bus, FakeHelper)
    await global_keys.start()
    helper = global_keys._helper
    await asyncio.sleep(0.05)
    helper.on_event({"access": {"tap": "on", "prompted": False, "granted": True}})
    bus.publish(TranscriptionChanged(ts=0.0, on=True, source="key"))
    await asyncio.sleep(0.05)
    await global_keys.close()
    assert helper.sent == [] and warnings == []


async def test_a_failing_start_calls_on_failed_and_the_app_runs_on(tmp_path):
    failures: list[str] = []
    factory = stand_in(tmp_path, ["failed"])
    global_keys = keys(tmp_path, EventBus(asyncio.get_running_loop()), factory, failures.append)
    await global_keys.start()
    await global_keys.close()
    assert failures == ["boom"]


async def test_a_key_registered_with_an_error_status_logs_a_warning(tmp_path, warnings):
    ready = {**READY, "keys": {"interrupt": "eventHotKeyExistsErr", "mute": "noErr"}}
    factory = stand_in(tmp_path, ["events"], ready=ready)
    global_keys = keys(tmp_path, EventBus(asyncio.get_running_loop()), factory)
    await global_keys.start()
    await global_keys.close()
    assert warnings == ["Global key interrupt registered with status eventHotKeyExistsErr"]


async def test_the_spec_carries_each_keys_modifiers_and_code(tmp_path):
    seen: list[dict] = []

    class Recorder:
        """Records the factory call; start and close do nothing."""

        def __init__(self, name, module, spec, **callbacks):
            seen.append({"name": name, "module": module, "spec": spec})

        def start(self):
            """Starts nothing."""

        def close(self):
            """Closes nothing."""

    global_keys = keys(tmp_path, EventBus(asyncio.get_running_loop()), Recorder)
    await global_keys.start()
    await global_keys.close()
    assert seen[0]["name"] == "hot-key"
    assert seen[0]["module"] == "jarvis.hotkeys.hotkey_host"
    assert seen[0]["spec"]["keys"] == [
        {"name": "interrupt", "modifiers": 0x900, "code": 50},
        {"name": "mute", "modifiers": 0x1100, "code": 46},
    ]


async def test_start_returns_while_the_helper_starts_and_close_waits_for_it(tmp_path):
    release = threading.Event()
    steps: list[str] = []

    class Slow:
        """Starts once `release` is set."""

        def __init__(self, name, module, spec, **callbacks):
            pass

        def start(self):
            """Waits for `release`."""
            release.wait(5)
            steps.append("started")

        def close(self):
            """Records the close."""
            steps.append("closed")

    global_keys = keys(tmp_path, EventBus(asyncio.get_running_loop()), Slow)
    await asyncio.wait_for(global_keys.start(), 1)
    assert steps == []
    release.set()
    await global_keys.close()
    assert steps == ["started", "closed"]


async def test_the_ready_line_logs_the_tap_and_the_grant_once(tmp_path, infos):
    global_keys = keys(tmp_path, EventBus(asyncio.get_running_loop()), FakeHelper)
    await global_keys.start()
    await global_keys.close()
    assert infos.count("Key tap: off, Input Monitoring missing") == 1


async def test_a_missing_grant_requests_at_each_transcription_start(tmp_path):
    bus = EventBus(asyncio.get_running_loop())
    global_keys = keys(tmp_path, bus, FakeHelper)
    await global_keys.start()
    helper = global_keys._helper
    await asyncio.sleep(0.05)
    for on in (True, False, True):
        bus.publish(TranscriptionChanged(ts=0.0, on=on, source="key"))
    await asyncio.sleep(0.05)
    await global_keys.close()
    assert helper.sent == [{"tap": "request"}, {"tap": "request"}]


async def test_a_tap_event_logs_at_info_while_transcription_is_on(tmp_path):
    lines: list[tuple[str, str]] = []
    sink = logger.add(
        lambda message: lines.append((message.record["level"].name, message.record["message"])),
        level="DEBUG",
    )
    bus = EventBus(asyncio.get_running_loop())
    global_keys = keys(tmp_path, bus, FakeHelper)
    await global_keys.start()
    helper = global_keys._helper
    await asyncio.sleep(0.05)
    helper.on_event({"tap": "typed"})
    bus.publish(TranscriptionChanged(ts=0.0, on=True, source="key"))
    await asyncio.sleep(0.05)
    helper.on_event({"tap": "paste"})
    helper.on_event({"tap": "focus"})
    await global_keys.close()
    logger.remove(sink)
    assert ("DEBUG", "Key tap: typed") in lines
    assert ("INFO", "Key tap: paste") in lines and ("INFO", "Key tap: focus") in lines
