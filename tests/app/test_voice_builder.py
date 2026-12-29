import asyncio
import io
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import voice_builder
from jarvis.app.mind_builder import MindBuilder
from jarvis.app.tools_builder import ToolsBuilder
from jarvis.app.voice_builder import VoiceBuilder
from jarvis.audio.address_classifier import AddressClassifier
from jarvis.audio.duplex_audio import DuplexAudio
from jarvis.config import JarvisConfig
from jarvis.machine.machine import Machine
from jarvis.speech.text_speech_output import TextSpeechOutput
from tests.app.test_core_builder import opened


async def test_a_text_mode_run_gets_the_text_output_and_a_controller_after_round_two(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    output = PlainTextOutput(io.StringIO())
    try:
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
            ToolsBuilder(config, Machine()).build(parts)
            MindBuilder(config, False, Machine()).build(parts)
            voice = VoiceBuilder(config, False, Machine(), object, object)
            voice.build(parts)
            await voice.controller(parts)
    finally:
        await parts.memory.close()
    assert (parts.tts, parts.speech_in) == (None, None)
    assert isinstance(parts.speech_out, TextSpeechOutput)
    phases = {system: status.status for system, status in parts.startup.systems.items()}
    assert phases["lexicon"] == "ready"
    assert parts.controller.view.state == "idle"


STOPS: list[str] = []


async def build_voice(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch, input_stream, output_stream
) -> tuple[list[tuple], list[tuple]]:
    """Builds voice mode with recording speech stand-ins; returns their argument lists."""
    parts = await opened(config, monkeypatch)
    parts.agents = None
    outputs: list[tuple] = []
    inputs: list[tuple] = []

    def speech_output(*args):
        outputs.append(args)
        return SimpleNamespace(stop=lambda: STOPS.append("stop"))

    def speech_input(*args, **kwargs):
        inputs.append(args)
        return SimpleNamespace()

    monkeypatch.setattr(voice_builder, "SpeechOutput", speech_output)
    monkeypatch.setattr(voice_builder, "SpeechInput", speech_input)
    try:
        VoiceBuilder(config, True, Machine(), input_stream, output_stream).build(parts)
        await parts.startup.run()
    finally:
        await parts.memory.close()
    return outputs, inputs


async def test_absent_factories_hand_one_duplex_audio_to_the_output_and_the_input(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    audio = config.audio.model_copy(update={"input_device": 3})
    config = config.model_copy(update={"audio": audio})
    outputs, inputs = await build_voice(config, monkeypatch, None, None)
    speaker = outputs[0][3]
    microphone = inputs[0][-3]
    duplex = speaker.__self__
    assert isinstance(duplex, DuplexAudio)
    assert microphone.__self__ is duplex
    assert (speaker.__name__, microphone.__name__) == ("output_stream", "input_stream")
    assert duplex._devices == (3, config.tts.output_device)
    assert duplex._echo_cancel is config.audio.echo_cancel
    assert duplex._helper is None


async def test_given_factories_reach_the_speech_output_and_input_directly(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    input_stream, output_stream = object(), object()
    outputs, inputs = await build_voice(config, monkeypatch, input_stream, output_stream)
    assert outputs[0][3] is output_stream
    assert inputs[0][-3] is input_stream


async def test_a_failed_audio_helper_stops_the_speech_output(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    STOPS.clear()
    outputs, _ = await build_voice(config, monkeypatch, None, None)
    duplex = outputs[0][3].__self__
    duplex._on_failed("restart cap")
    await asyncio.sleep(0)
    assert STOPS == ["stop"]


async def test_load_vad_leaves_the_embedder_unloaded(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    loads: list[str] = []
    monkeypatch.setattr(parts.embedder, "load", lambda: loads.append("load"), raising=False)
    parts.agents = None
    monkeypatch.setattr(voice_builder, "SpeechOutput", lambda *a: SimpleNamespace())
    monkeypatch.setattr(voice_builder, "SpeechInput", lambda *a, **k: SimpleNamespace())
    try:
        VoiceBuilder(config, True, Machine(), object, object).build(parts)
        await parts.startup.run()
    finally:
        await parts.memory.close()
    assert loads == []


def test_the_address_classifier_loads_the_shipped_weights(config: JarvisConfig):
    judge = voice_builder.address_classifier(config, SimpleNamespace(embedder=object()))
    assert isinstance(judge.__self__, AddressClassifier)
