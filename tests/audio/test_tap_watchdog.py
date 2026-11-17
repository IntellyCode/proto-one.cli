# ruff: noqa: N802

from functools import partial

import pytest
from loguru import logger

from jarvis.audio import voice_processing_engine
from jarvis.audio.tap_watchdog import TapWatchdog
from tests.audio.test_voice_processing_engine import (
    FakeEngine,
    FakeFormat,
    FakeInputNode,
    FakePlayerNode,
    open_stream,
)


class FakeTimer:
    """A timer that never runs on its own; the test fires it."""

    made: list["FakeTimer"] = []

    def __init__(self, interval, function):
        self.interval = interval
        self.function = function
        self.daemon = False
        self.started = False
        self.cancelled = False
        FakeTimer.made.append(self)

    def start(self):
        """Records the start."""
        self.started = True

    def cancel(self):
        """Records the cancel."""
        self.cancelled = True


class TapNode(FakeInputNode):
    """An input node that records its installed and removed taps."""

    def __init__(self, order):
        super().__init__(order)
        self.taps: list[object] = []
        self.removed = 0

    def installTapOnBus_bufferSize_format_block_(self, bus, size, fmt, block):
        """Records the tap block."""
        self.taps.append(block)

    def removeTapOnBus_(self, bus):
        """Records the removal."""
        self.removed += 1


@pytest.fixture(autouse=True)
def timers(monkeypatch):
    """Routes every watchdog the engine builds to `FakeTimer`."""
    FakeTimer.made = []
    monkeypatch.setattr(
        voice_processing_engine, "TapWatchdog", partial(TapWatchdog, timer_factory=FakeTimer)
    )
    return FakeTimer.made


def test_a_stalled_tap_builds_a_second_engine_with_a_second_tap_and_a_second_stall_reports(
    monkeypatch, timers
):
    engines = [FakeEngine(), FakeEngine()]
    for engine in engines:
        engine.node = TapNode(engine.order)
    queue = list(engines)

    class EngineClass:
        """Allocation hands out the engines in order."""

        @staticmethod
        def alloc():
            return queue.pop(0)

    monkeypatch.setattr(voice_processing_engine, "AVAudioEngine", EngineClass)
    monkeypatch.setattr(voice_processing_engine, "AVAudioPlayerNode", FakePlayerNode)
    monkeypatch.setattr(voice_processing_engine, "AVAudioFormat", FakeFormat)
    silent: list[int] = []
    errors: list[str] = []
    sink = logger.add(errors.append, level="ERROR", format="{message}")
    processing = voice_processing_engine.VoiceProcessingEngine(
        "min", True, True, 6.0, lambda: silent.append(1)
    )
    processing.start()
    stream = open_stream(processing)
    stream.start()
    assert timers[0].interval == 6.0
    timers[0].function()
    first, second = engines
    assert (first.stops, first.node.enabled, first.node.removed) == (1, [True, False], 1)
    assert (len(first.node.taps), len(second.node.taps)) == (1, 1)
    assert second.node.enabled == [True]
    assert silent == []
    timers[1].function()
    logger.remove(sink)
    assert silent == [1]
    assert errors == ["Microphone tap silent after the audio engine rebuild\n"]


class Player(FakePlayerNode):
    """A player node that accepts the stop of a closing output stream."""

    def stop(self):
        """Accepts the stop."""


def started_pair(monkeypatch, second_starts: bool):
    """Returns a started engine, its two fake engines and its output stream."""
    engines = [FakeEngine(), FakeEngine()]
    engines[1].start_result = second_starts
    for engine in engines:
        engine.node = TapNode(engine.order)
    queue = list(engines)

    class EngineClass:
        """Allocation hands out the engines in order."""

        @staticmethod
        def alloc():
            return queue.pop(0)

    monkeypatch.setattr(voice_processing_engine, "AVAudioEngine", EngineClass)
    monkeypatch.setattr(voice_processing_engine, "AVAudioPlayerNode", Player)
    monkeypatch.setattr(voice_processing_engine, "AVAudioFormat", FakeFormat)
    processing = voice_processing_engine.VoiceProcessingEngine("min", True, True, 6.0, lambda: None)
    processing.start()
    open_stream(processing).start()
    output = processing.output_stream(
        samplerate=24000.0,
        blocksize=512,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda *args: None,
    )
    return engines, output


def test_closing_the_output_after_a_failed_rebuild_stops_nothing_and_raises_nothing(
    monkeypatch, timers
):
    engines, output = started_pair(monkeypatch, second_starts=False)
    timers[0].function()
    output.close()
    assert [engine.stops for engine in engines] == [1, 1]


def test_a_stall_after_the_output_closed_builds_no_second_engine(monkeypatch, timers):
    engines, output = started_pair(monkeypatch, second_starts=True)
    output.close()
    timers[0].function()
    assert engines[0].stops == 1
    assert engines[1].order == []
    assert engines[1].node.taps == []


def test_a_delivered_buffer_cancels_the_wait_and_resets_the_count():
    stalls: list[int] = []
    timers: list[FakeTimer] = []

    def factory(interval, function):
        timers.append(FakeTimer(interval, function))
        return timers[-1]

    watchdog = TapWatchdog(3.0, stalls.append, factory)
    watchdog.arm()
    watchdog.beat()
    assert timers[0].cancelled
    watchdog.arm()
    timers[1].function()
    assert stalls == [1]
