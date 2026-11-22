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
from jarvis.audio.duplex_audio import DuplexAudio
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
    assert (parts.tts, parts.speech_in) == (None, None)
    assert isinstance(parts.speech_out, TextSpeechOutput)
    phases = {system: status.status for system, status in parts.startup.systems.items()}
    assert (phases["lexicon"], phases["people"]) == ("ready", "ready")
    assert parts.controller.view.state == "idle"
    assert parts.controller._interjection._presented == parts.gate.present
    assert parts.controller._queue._ended == parts.gate.ended


async def test_echo_cancel_hands_one_duplex_audio_to_the_output_and_the_input(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    audio = config.audio.model_copy(update={"echo_cancel": True, "input_device": 3})
    config = config.model_copy(update={"audio": audio})
    parts = await opened(config, monkeypatch)
    parts.pool = SimpleNamespace(running=lambda: True)
    parts.worker = SimpleNamespace(feed=SimpleNamespace(entries=lambda: []))
    input_stream, output_stream = object(), object()
    outputs: list[tuple] = []
    inputs: list[tuple] = []

    def speech_output(*args):
        outputs.append(args)
        return SimpleNamespace()

    def speech_input(*args):
        inputs.append(args)
        return SimpleNamespace()

    monkeypatch.setattr(voice_builder, "SpeechOutput", speech_output)
    monkeypatch.setattr(voice_builder, "SpeechInput", speech_input)
    try:
        VoiceBuilder(config, True, input_stream, output_stream).build(parts)
        await parts.startup.run()
    finally:
        await parts.memory.close()
    speaker = outputs[0][2]
    microphone = inputs[0][-1]
    duplex = speaker.__self__
    assert isinstance(duplex, DuplexAudio)
    assert microphone.__self__ is duplex
    assert (speaker.__name__, microphone.__name__) == ("output_stream", "input_stream")
    assert duplex._devices == (3, config.tts.output_device)
    assert (duplex._output_factory, duplex._input_factory) == (output_stream, input_stream)
    assert config.audio.echo_cancel is True
