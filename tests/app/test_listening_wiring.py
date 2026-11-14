import asyncio
import io
import json
import time
from collections.abc import Callable
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import core_builder, mind_builder, voice_builder
from jarvis.app.jarvis_app import JarvisApp
from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.character.turn_signal_detector import TurnSignalDetector
from jarvis.config import JarvisConfig
from jarvis.contracts import Event, ListeningChanged, TurnRecorded
from jarvis.lexicon.ordinary_words import VOCABULARY
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import turn

PIECES = ["<unk>", "▁the", "▁um"]


@pytest.fixture(autouse=True)
def vocabulary(config: JarvisConfig):
    path = config.paths.models_dir / VOCABULARY
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"joint": {"vocabulary": PIECES}}))


class AppEmbedder(FakeEmbedder):
    """`FakeEmbedder` with the app's lazy `load` step."""

    def load(self) -> None:
        """The fake vectors are computed on each call."""


class FakeDevice:
    """Stand-in for speech input and speech output; records its stops and mute calls."""

    def __init__(self, name: str, stopped: list[str]):
        self._name = name
        self._stopped = stopped
        self.user_muted: list[bool] = []

    async def start(self):
        """Does nothing."""

    async def load(self):
        """Does nothing."""

    def open(self):
        """Does nothing."""

    async def stop(self):
        """Appends the device name to `stopped`."""

    async def close(self):
        """Appends the device name to `stopped`."""

    def set_muted(self, muted: bool):
        """Does nothing."""

    def set_user_muted(self, muted: bool):
        """Records the owner's gate."""
        self.user_muted.append(muted)

    def set_barge_in_mode(self, active: bool):
        """Does nothing."""

    def recent_audio(self, seconds: float):
        """Returns no audio."""
        return None

    def abandon(self):
        """Does nothing."""

    def is_playing(self) -> bool:
        """Returns False."""
        return False

    def current_clause_text(self):
        """Returns None."""
        return None

    def latest_state(self):
        """Returns None."""
        return None

    def recent_frames(self, n: int) -> list:
        """Returns no frames."""
        return []

    def ensure(self):
        """Does nothing."""


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    rig = SimpleNamespace(gateway=FakeClaudeGateway(), buses=[], brains=[])
    rig.gateway.denied = {"personality", "probe", "sleep_light"}

    class RecordingBus(EventBus):
        def __init__(self, loop: asyncio.AbstractEventLoop):
            super().__init__(loop)
            self.events: list[Event] = []
            rig.buses.append(self)

        def publish(self, event: Event):
            self.events.append(event)
            super().publish(event)

    class RecordingBrain(Brain):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            rig.brains.append(self)

    monkeypatch.setattr(core_builder, "EventBus", RecordingBus)
    monkeypatch.setattr(mind_builder, "Brain", RecordingBrain)
    monkeypatch.setattr(core_builder, "ClaudeGateway", lambda *args, **kwargs: rig.gateway)
    monkeypatch.setattr(core_builder, "Embedder", lambda *args: AppEmbedder())
    return rig


def recording_devices(rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
    stopped: list[str] = []
    rig.speech_inputs = []

    def speech_input(*args):
        device = FakeDevice("speech_in", stopped)
        rig.speech_inputs.append(device)
        return device

    async def idle(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(voice_builder, "SpeechInput", speech_input)
    monkeypatch.setattr(
        voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped)
    )
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    monkeypatch.setattr(TurnSignalDetector, "run", idle)
    return stopped


async def until(
    condition: Callable[[], bool],
    timeout: float = 5.0,
    *,
    app: asyncio.Task | None = None,
):
    deadline = time.monotonic() + timeout
    while not condition():
        assert app is None or not app.done(), "the Jarvis app ended before the condition was met"
        assert time.monotonic() < deadline, "condition unmet before the timeout"
        await asyncio.sleep(0.01)


async def test_voice_mode_builds_the_gate_and_the_mute_tool(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    recording_devices(rig, monkeypatch)
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "voice", False).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        await until(lambda: "mute" in rig.brains[0].tools.names, app=run)
        tools = rig.brains[0].tools
        assert "mute" in tools.names
        mute = next(definition for definition in tools.tools if definition.name == "mute")
        result = await mute.handler({})
        assert result["content"][0]["text"] == (
            "Listening stops when this reply ends; the reply ends here."
        )
        assert rig.speech_inputs[0].user_muted == []
        events = rig.buses[0].events
        record = turn("T-9", "C-1", time.time(), "Of course.", speaker="assistant")
        rig.buses[0].publish(TurnRecorded(ts=time.time(), record=record))
        await until(lambda: any(isinstance(e, ListeningChanged) for e in events), app=run)
        changes = [e for e in events if isinstance(e, ListeningChanged)]
        assert (changes[-1].muted, changes[-1].reason) == (True, "said_for_else")
        assert rig.speech_inputs[0].user_muted == [True]
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0


async def test_text_mode_builds_no_gate_and_no_mute_tool(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    recording_devices(rig, monkeypatch)
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", False).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        assert "mute" not in rig.brains[0].tools.names
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
