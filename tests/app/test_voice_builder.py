import io

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app.mind_builder import MindBuilder
from jarvis.app.voice_builder import VoiceBuilder
from jarvis.app.worker_builder import WorkerBuilder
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
