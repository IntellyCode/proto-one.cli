import io
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import voice_builder
from jarvis.app.mind_builder import MindBuilder
from jarvis.app.voice_builder import VoiceBuilder
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.audio import voice_processing_engine
from jarvis.audio.voice_processing_engine import VoiceProcessingEngine
from jarvis.config import JarvisConfig
from jarvis.speech.text_speech_output import TextSpeechOutput
from tests.app.test_core_builder import opened


async def test_a_text_mode_run_gets_the_text_output_and_a_controller_after_round_two(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    output = PlainTextOutput(io.StringIO())
    try:
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
            WorkerBuilder(config).build(parts)
            MindBuilder(config, False).build(parts)
            voice = VoiceBuilder(config, False, object, object)
            voice.build(parts)
            await voice.controller(parts)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert (parts.tts, parts.speech_in, parts.smart_turn) == (None, None, None)
    assert isinstance(parts.speech_out, TextSpeechOutput)
    assert parts.calibration == config.paths.data_dir / "turn_calibration.json"
    phases = {system: status.status for system, status in parts.startup.systems.items()}
    assert (phases["lexicon"], phases["people"]) == ("ready", "ready")
    assert parts.controller.view.state == "idle"
    assert parts.controller._interjection._presented == parts.gate.present
    assert parts.controller._queue._ended == parts.gate.ended


def test_the_guard_fails_a_start_that_allocates_the_real_engine():
    with pytest.raises(pytest.fail.Exception):
        VoiceProcessingEngine("min", True, True, 6.0, lambda: None).start()


async def test_echo_cancel_hands_the_engine_streams_to_the_senses(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    config = config.model_copy(
        update={"audio": config.audio.model_copy(update={"echo_cancel": True})}
    )
    parts = await opened(config, monkeypatch)
    parts.pool = SimpleNamespace(running=lambda: True)
    parts.worker = SimpleNamespace(feed=SimpleNamespace(entries=lambda: []))
    streams = SimpleNamespace(input_stream=object(), output_stream=object())
    outputs: list[tuple] = []
    inputs: list[tuple] = []

    class FakeEngine:
        """An engine that starts and offers its two streams."""

        def __init__(self, ducking, advanced, agc, tap_timeout_s, on_silent):
            self.input_stream = streams.input_stream
            self.output_stream = streams.output_stream

        def start(self):
            """Leaves the engine started."""

    def speech_output(*args):
        outputs.append(args)
        return SimpleNamespace()

    def speech_input(*args):
        inputs.append(args)
        return SimpleNamespace()

    monkeypatch.setattr(voice_processing_engine, "VoiceProcessingEngine", FakeEngine)
    monkeypatch.setattr(voice_builder, "SpeechOutput", speech_output)
    monkeypatch.setattr(voice_builder, "SpeechInput", speech_input)
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    try:
        VoiceBuilder(config, True, object, object).build(parts)
        await parts.startup.run()
    finally:
        await parts.memory.close()
    assert outputs[0][2] is streams.output_stream
    assert inputs[0][-2] is streams.input_stream
    assert config.audio.echo_cancel is True


async def test_a_failed_start_keeps_the_injected_streams_and_turns_echo_cancel_off(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    config = config.model_copy(
        update={"audio": config.audio.model_copy(update={"echo_cancel": True})}
    )
    parts = await opened(config, monkeypatch)
    parts.pool = SimpleNamespace(running=lambda: True)
    parts.worker = SimpleNamespace(feed=SimpleNamespace(entries=lambda: []))
    input_stream, output_stream = object(), object()
    outputs: list[tuple] = []
    inputs: list[tuple] = []

    class FailingEngine:
        """An engine whose start raises."""

        def __init__(self, ducking, advanced, agc, tap_timeout_s, on_silent):
            pass

        def start(self):
            raise RuntimeError("voice processing failed to start")

    def speech_output(*args):
        outputs.append(args)
        return SimpleNamespace()

    def speech_input(*args):
        inputs.append(args)
        return SimpleNamespace()

    monkeypatch.setattr(voice_processing_engine, "VoiceProcessingEngine", FailingEngine)
    monkeypatch.setattr(voice_builder, "SpeechOutput", speech_output)
    monkeypatch.setattr(voice_builder, "SpeechInput", speech_input)
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    try:
        VoiceBuilder(config, True, input_stream, output_stream).build(parts)
        await parts.startup.run()
    finally:
        await parts.memory.close()
    assert outputs[0][2] is output_stream
    assert inputs[0][-2] is input_stream
    assert config.audio.echo_cancel is False
