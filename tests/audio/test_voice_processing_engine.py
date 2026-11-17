# ruff: noqa: N802

import pytest
from loguru import logger

from jarvis.audio import avfaudio, voice_processing_engine
from jarvis.audio.voice_processing_engine import VoiceProcessingEngine

RATE = 48000.0
CHANNELS = 2

SELECTORS = {
    "AVAudioEngine": [
        "outputNode",
        "inputNode",
        "attachNode:",
        "connect:to:format:",
        "mainMixerNode",
        "prepare",
        "startAndReturnError:",
        "stop",
    ],
    "AVAudioInputNode": [
        "setVoiceProcessingEnabled:error:",
        "setVoiceProcessingOtherAudioDuckingConfiguration:",
        "voiceProcessingOtherAudioDuckingConfiguration",
        "setVoiceProcessingAGCEnabled:",
        "outputFormatForBus:",
        "installTapOnBus:bufferSize:format:block:",
        "removeTapOnBus:",
    ],
    "AVAudioPlayerNode": ["play", "scheduleBuffer:completionHandler:"],
    "AVAudioFormat": ["sampleRate", "channelCount"],
    "AVAudioPCMBuffer": [
        "setFrameLength:",
        "initWithPCMFormat:frameCapacity:",
        "floatChannelData",
        "frameLength",
    ],
}


class FakeOutputFormat:
    """An input node's bus-0 format with a fixed rate and channel count."""

    def sampleRate(self):
        """Returns the sample rate."""
        return RATE

    def channelCount(self):
        """Returns the channel count."""
        return CHANNELS


class FakeInputNode:
    """An input node that records each enable call and answers bus 0 with a fixed format."""

    def __init__(self, order: list[str]):
        self.order = order
        self.enabled: list[bool] = []
        self.ducking: list[object] = []
        self.agc: list[bool] = []
        self.error: Exception | None = None

    def setVoiceProcessingEnabled_error_(self, enabled, error):
        """Records the enable call and reports it as PyObjC does: a success flag and an error."""
        self.order.append("setVoiceProcessingEnabled:error:")
        self.enabled.append(enabled)
        return True, None

    def setVoiceProcessingOtherAudioDuckingConfiguration_(self, configuration):
        """Records the ducking configuration."""
        self.order.append("setVoiceProcessingOtherAudioDuckingConfiguration:")
        self.ducking.append(configuration)

    def voiceProcessingOtherAudioDuckingConfiguration(self):
        """Returns the last ducking configuration set."""
        return self.ducking[-1]

    def setVoiceProcessingAGCEnabled_(self, enabled):
        """Records the automatic gain control setting."""
        self.agc.append(enabled)

    def outputFormatForBus_(self, bus):
        """Returns the bus-0 format, or raises the format error."""
        if self.error is not None:
            raise self.error
        return FakeOutputFormat()


class FakePlayerNode:
    """A player node created through `alloc().init()`."""

    @classmethod
    def alloc(cls):
        """Returns an uninitialised player node."""
        return cls()

    def init(self):
        """Returns the player node."""
        return self


class FakeFormat:
    """A 24 kHz mono output format created through `alloc().initStandardFormat...`."""

    @classmethod
    def alloc(cls):
        """Returns an uninitialised format."""
        return cls()

    def initStandardFormatWithSampleRate_channels_(self, rate, channels):
        """Stores the rate and channel count and returns the format."""
        self.rate = rate
        self.channels = channels
        return self


class FakeError:
    """An `NSError` from the audio engine's failed start."""

    def domain(self):
        """Returns the error domain."""
        return "com.apple.coreaudio.avfaudio"

    def code(self):
        """Returns the error code."""
        return -10875


class FakeEngine:
    """An engine that records each setup call and reports the configured start result."""

    def __init__(self):
        self.order: list[str] = []
        self.node = FakeInputNode(self.order)
        self.mixer = object()
        self.attached: list[object] = []
        self.connections: list[tuple[object, object, object]] = []
        self.prepared = 0
        self.start_result = True
        self.stops = 0

    def init(self):
        """Returns the engine."""
        return self

    def outputNode(self):
        """Records the output node touch."""
        self.order.append("outputNode")

    def inputNode(self):
        """Returns the input node."""
        self.order.append("inputNode")
        return self.node

    def attachNode_(self, node):
        """Records the attached node."""
        self.attached.append(node)

    def mainMixerNode(self):
        """Returns the main mixer."""
        self.order.append("mainMixerNode")
        return self.mixer

    def connect_to_format_(self, node, destination, format):
        """Records the connection and its format."""
        self.connections.append((node, destination, format))

    def prepare(self):
        """Records the preparation."""
        self.prepared += 1

    def startAndReturnError_(self, error):
        """Reports the start result as PyObjC does: a success flag and an error."""
        self.order.append("startAndReturnError:")
        if self.start_result:
            return True, None
        return False, FakeError()

    def stop(self):
        """Records the stop."""
        self.stops += 1


def install_fakes(monkeypatch, engine):
    """Puts the fake engine, player node and format on the engine module."""

    class EngineClass:
        """Allocation hands back `engine`."""

        @staticmethod
        def alloc():
            return engine

    monkeypatch.setattr(voice_processing_engine, "AVAudioEngine", EngineClass)
    monkeypatch.setattr(voice_processing_engine, "AVAudioPlayerNode", FakePlayerNode)
    monkeypatch.setattr(voice_processing_engine, "AVAudioFormat", FakeFormat)


def install_stream(monkeypatch):
    """Puts a recording `TapInputStream` on the engine module and returns its records."""
    made: list[tuple[object, float]] = []

    class Stream:
        """Records the node and rate it is built with."""

        def __init__(self, node, rate, callback, watchdog):
            made.append((node, rate))

    monkeypatch.setattr(voice_processing_engine, "TapInputStream", Stream)
    return made


def open_stream(processing):
    """Returns the input stream of a started engine."""
    return processing.input_stream(
        samplerate=16000.0,
        blocksize=1024,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda *args: None,
    )


@pytest.fixture
def lines():
    """Collects every INFO line logged during the test."""
    messages: list[str] = []
    sink = logger.add(messages.append, level="INFO", format="{message}")
    yield messages
    logger.remove(sink)


def test_a_started_engine_logs_its_format_and_input_stream_matches_it(monkeypatch, lines):
    engine = FakeEngine()
    install_fakes(monkeypatch, engine)
    made = install_stream(monkeypatch)
    processing = VoiceProcessingEngine("min", True, True, 6.0, lambda: None)
    processing.start()
    assert [line.strip() for line in lines] == [
        "Voice processing at 48000.0 Hz across 2 channels, ducking (advanced, level) (True, 10)"
    ]
    open_stream(processing)
    assert made == [(engine.node, RATE)]


def test_voice_processing_is_enabled_after_the_output_node_and_the_main_mixer(monkeypatch):
    engine = FakeEngine()
    install_fakes(monkeypatch, engine)
    VoiceProcessingEngine("min", True, True, 6.0, lambda: None).start()
    enabled = engine.order.index("setVoiceProcessingEnabled:error:")
    assert engine.order.index("outputNode") < enabled
    assert engine.order.index("mainMixerNode") < enabled


def test_the_engine_sets_the_configured_ducking_before_it_starts(monkeypatch):
    engine = FakeEngine()
    install_fakes(monkeypatch, engine)
    VoiceProcessingEngine("mid", True, False, 6.0, lambda: None).start()
    ducking = "setVoiceProcessingOtherAudioDuckingConfiguration:"
    assert [step for step in engine.order if step in (ducking, "startAndReturnError:")] == [
        ducking,
        "startAndReturnError:",
    ]
    assert engine.node.ducking == [(True, 20)]
    assert engine.node.agc == [False]


def test_a_failed_start_stops_the_engine_and_disables_voice_processing(monkeypatch):
    engine = FakeEngine()
    engine.start_result = False
    install_fakes(monkeypatch, engine)
    with pytest.raises(RuntimeError, match="audio engine failed to start") as raised:
        VoiceProcessingEngine("min", True, True, 6.0, lambda: None).start()
    assert "com.apple.coreaudio.avfaudio -10875" in str(raised.value)
    assert engine.stops == 1
    assert engine.node.enabled == [True, False]


def test_a_format_error_propagates_after_the_engine_is_stopped(monkeypatch):
    engine = FakeEngine()
    failure = RuntimeError("format unavailable")
    engine.node.error = failure
    install_fakes(monkeypatch, engine)
    with pytest.raises(RuntimeError) as raised:
        VoiceProcessingEngine("min", True, True, 6.0, lambda: None).start()
    assert raised.value is failure
    assert engine.stops == 1
    assert engine.node.enabled == [True, False]


def test_every_selector_the_engine_calls_is_answered_by_the_real_classes():
    missing = [
        f"{name}.{selector}"
        for name, selectors in SELECTORS.items()
        for selector in selectors
        if not avfaudio._NAMESPACE[name].instancesRespondToSelector_(selector.encode())
    ]
    assert missing == []
