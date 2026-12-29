import asyncio
import io
import json
import time
from collections.abc import Callable
from functools import partialmethod
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import app_lifecycle, core_builder, jarvis_app, mind_builder, voice_builder
from jarvis.app.jarvis_app import JarvisApp
from jarvis.app.reload_state import ReloadState
from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    ClauseStarted,
    ConversationEnded,
    ConversationStarted,
    Event,
    SystemStatusChanged,
    TurnRecorded,
    UserTextSubmitted,
)
from jarvis.lexicon.ordinary_words import VOCABULARY
from jarvis.machine.machine import Machine
from jarvis.memory import MemoryStore
from jarvis.notes import Notes
from jarvis.sdk.run_result import RunResult
from jarvis.ui import TerminalUI, terminal_ui
from jarvis.ui.jarvis_tui import JarvisTui
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_sdk_session import Hold
from tests.fakes.speak_call import speak
from tests.turns.fakes import drain

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)
PIECES = ["<unk>", "▁the", "▁um"]


@pytest.fixture(autouse=True)
def vocabulary(config: JarvisConfig):
    path = config.paths.models_dir / VOCABULARY
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"joint": {"vocabulary": PIECES}}))


class AppEmbedder(FakeEmbedder):
    """`FakeEmbedder` with the app's lazy `load` step."""

    def load(self) -> None:
        """Matches the app's lazy load; the fake vectors are computed on each call."""

    async def load_async(self) -> None:
        """Matches the app's load step."""

    def close(self) -> None:
        """Matches the app's close step."""


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    rig = SimpleNamespace(gateway=FakeClaudeGateway(), buses=[], brains=[])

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
    return rig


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


def of_type[T: Event](events: list[Event], kind: type[T]) -> list[T]:
    return [event for event in events if isinstance(event, kind)]


async def test_text_mode_answers_and_ends_the_conversation_on_exit(
    config: JarvisConfig, rig: SimpleNamespace
):
    rig.gateway.script("responder", [*speak("Hello ", "Alex."), RESULT])
    out = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=PlainTextOutput(out)):
        run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0

    user, reply = (event.record for event in of_type(events, TurnRecorded))
    assert (user.speaker, user.channel, user.text) == ("user", "text", "hello Jarvis")
    assert (reply.speaker, reply.text) == ("assistant", "Hello Alex.")
    assert "Jarvis: Hello Alex." in out.getvalue()
    ended = of_type(events, ConversationEnded)
    assert [event.conversation_id for event in ended] == [user.conversation_id]
    assert [open_["role"] for open_ in rig.gateway.opens] == ["responder"]


async def test_ctrl_d_during_speech_leaves_only_the_final_line(
    config: JarvisConfig,
    rig: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
):
    monkeypatch.setattr(terminal_ui.sys.stdout, "isatty", lambda: True)
    headless = partialmethod(JarvisTui.run_async, headless=True, size=(130, 42))
    monkeypatch.setattr(JarvisTui, "run_async", headless)
    uis: list[TerminalUI] = []

    class RecordingUI(TerminalUI):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            uis.append(self)

    monkeypatch.setattr(voice_builder, "TerminalUI", RecordingUI)
    rig.gateway.script("responder", [*speak("It shows the pattern. "), Hold()])
    run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
    await until(lambda: rig.brains and rig.gateway.opens and uis, app=run)
    tui = uis[0]._view
    assert isinstance(tui, JarvisTui)
    await until(lambda: tui.is_running and tui.plate.is_mounted, app=run)
    rig.buses[0].publish(UserTextSubmitted(ts=time.time(), text="hello Jarvis"))
    events = rig.buses[0].events
    await until(
        lambda: any(event.text.startswith("It shows") for event in of_type(events, ClauseStarted)),
        app=run,
    )
    await tui.run_action("quit")
    assert await asyncio.wait_for(run, 30.0) == 0

    out, err = capfd.readouterr()
    assert (out, err) == ("Jarvis stopped; the conversation is saved.\n", "")
    replies = [e.record for e in of_type(events, TurnRecorded) if e.record.speaker == "assistant"]
    assert replies[-1].was_interrupted


class FakeDevice:
    """Stand-in for speech input, and speech output that records its stop in `stopped`."""

    def __init__(self, name: str, stopped: list[str]):
        self._name = name
        self._stopped = stopped

    async def start(self):
        """Does nothing."""

    async def load(self):
        """Does nothing."""

    def open(self):
        """Does nothing."""

    async def stop(self):
        """Appends the device name to `stopped`."""
        self._stopped.append(self._name)

    async def close(self):
        """Appends the device name to `stopped`."""
        self._stopped.append(self._name)

    def set_muted(self, muted: bool):
        """Does nothing."""

    def is_playing(self) -> bool:
        """Returns False."""
        return False

    def hold(self, held: bool):
        """Does nothing."""

    def set_user_muted(self, muted: bool):
        """Does nothing."""


class FailingController:
    """Stand-in for `TurnController` whose barge-in raises."""

    state = "idle"

    def __init__(self, *args, **kwargs):
        pass

    async def run(self, opened: asyncio.Event):
        """Waits until cancelled."""
        await asyncio.Event().wait()

    async def barge_in(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("barge-in failed")


async def test_shutdown_stops_every_component_when_earlier_steps_raise(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    stopped: list[str] = []

    async def fail(self):
        raise RuntimeError("close failed")

    close_database = MemoryStore.close

    async def record_database(self):
        await close_database(self)
        stopped.append("database")

    monkeypatch.setattr(
        voice_builder, "SpeechInput", lambda *args, **kwargs: FakeDevice("speech_in", stopped)
    )
    monkeypatch.setattr(
        voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped)
    )
    monkeypatch.setattr(voice_builder, "TurnController", FailingController)
    monkeypatch.setattr(Brain, "close", fail)
    monkeypatch.setattr(MemoryStore, "close", record_database)
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "voice", Machine(embedder=AppEmbedder())).run())
        await until(lambda: len(rig.gateway.opens) == 1, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert stopped == ["speech_out", "speech_in", "database"]


class FailingMicrophone(FakeDevice):
    """Stand-in for speech input whose open raises, as a microphone that fails to open."""

    def open(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("microphone failed to open")


async def test_startup_failure_shuts_down_every_started_component(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    stopped: list[str] = []
    close_brain = Brain.close
    close_database = MemoryStore.close

    async def record_brain(self, reloading):
        await close_brain(self, reloading)
        stopped.append("brain")

    async def record_database(self):
        await close_database(self)
        stopped.append("database")

    monkeypatch.setattr(
        voice_builder,
        "SpeechInput",
        lambda *args, **kwargs: FailingMicrophone("speech_in", stopped),
    )
    monkeypatch.setattr(
        voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped)
    )
    monkeypatch.setattr(Brain, "close", record_brain)
    monkeypatch.setattr(MemoryStore, "close", record_database)
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        with pytest.raises(RuntimeError, match="microphone failed to open"):
            app = JarvisApp(config, "voice", Machine(embedder=AppEmbedder()))
            await asyncio.wait_for(app.run(), 10.0)
    assert stopped == ["brain", "speech_out", "speech_in", "database"]
    assert len(rig.gateway.opens) == 1
    assert all(session.closed for session in rig.gateway.sessions)
    failed = [
        event.status
        for event in of_type(rig.buses[0].events, SystemStatusChanged)
        if event.status.status == "failed"
    ]
    assert [(status.system, status.detail) for status in failed] == [
        ("microphone", "microphone failed to open")
    ]


async def run_voice_app(config: JarvisConfig, rig: SimpleNamespace, monkeypatch):
    stopped: list[str] = []
    rig.speech_inputs = []

    def speech_input(*args, **kwargs):
        rig.speech_inputs.append(args)
        return FakeDevice("speech_in", stopped)

    monkeypatch.setattr(voice_builder, "SpeechInput", speech_input)
    monkeypatch.setattr(
        voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped)
    )
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "voice", Machine(embedder=AppEmbedder())).run())
        await until(lambda: len(rig.gateway.opens) == 1, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0


async def test_voice_mode_loads_its_systems_in_rounds(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    await run_voice_app(config, rig, monkeypatch)
    assert len(rig.speech_inputs) == 1
    events = rig.buses[0].events
    assert systems(events, "loading") == [
        "database",
        "lexicon",
        "vad",
        "embedder",
        "parakeet",
        "pocket_tts",
        "mind",
        "input",
        "microphone",
    ]
    ready = systems(events, "ready")
    rounds = [{"database"}, {"lexicon", "vad"}, {"parakeet", "pocket_tts", "embedder", "mind"}]
    rounds += [{"input"}, {"microphone"}]
    starts = [0, 1, 3, 7, 8]
    assert [set(ready[i : i + len(r)]) for i, r in zip(starts, rounds, strict=True)] == rounds


def systems(events: list[Event], phase: str) -> list[str]:
    return [
        event.status.system
        for event in of_type(events, SystemStatusChanged)
        if event.status.status == phase
    ]


async def test_startup_reports_each_system_and_a_line_typed_before_ready_waits_for_it(
    config: JarvisConfig, rig: SimpleNamespace
):
    rig.gateway.script("responder", [*speak("Hello Alex."), RESULT])
    release = asyncio.Event()
    open_session = rig.gateway.open_mind

    async def held_mind(*args, **kwargs):
        await release.wait()
        return await open_session(*args, **kwargs)

    rig.gateway.open_mind = held_mind
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
        await until(
            lambda: rig.buses and "mind" in systems(rig.buses[0].events, "loading"), app=run
        )
        events = rig.buses[0].events
        pipe.send_text("hello Jarvis\r")
        await until(lambda: of_type(events, UserTextSubmitted), app=run)
        await drain()
        assert of_type(events, TurnRecorded) == []
        assert "input" not in systems(events, "ready")
        release.set()
        await until(lambda: len(of_type(events, TurnRecorded)) == 2, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    user = of_type(events, TurnRecorded)[0].record
    assert (user.speaker, user.text) == ("user", "hello Jarvis")
    ready = systems(events, "ready")
    assert ready[:2] == ["database", "lexicon"]
    assert set(ready[2:4]) == {"embedder", "mind"}
    assert ready[4:] == ["input"]
    assert systems(events, "closed") == [
        "background",
        "loop_watch",
        "input",
        "mind",
        "conversation",
        "embedder",
        "database",
    ]


@pytest.fixture
def reloads(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    reloads = SimpleNamespace(requests=asyncio.Queue(), errors=[])

    async def check() -> str | None:
        return reloads.errors.pop(0) if reloads.errors else None

    async def wait_reload(self):
        await reloads.requests.get()

    monkeypatch.setattr(TerminalUI, "wait_reload", wait_reload)
    monkeypatch.setattr(app_lifecycle, "ReloadPreflight", lambda *_: SimpleNamespace(check=check))
    return reloads


def script_reload_roles(rig: SimpleNamespace):
    rig.gateway.script("responder", [*speak("Hello ", "Alex."), RESULT])


async def test_a_reload_saves_the_state_and_the_next_start_resumes_the_conversation(
    config: JarvisConfig, rig: SimpleNamespace, reloads: SimpleNamespace
):
    script_reload_roles(rig)
    out = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=PlainTextOutput(out)):
        run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2, app=run)
        reloads.requests.put_nowait(None)
        assert await asyncio.wait_for(run, 10.0) == jarvis_app.RELOAD_CODE
    user = of_type(events, TurnRecorded)[0].record
    assert of_type(events, ConversationEnded) == []
    path = config.paths.data_dir / "run" / "reload.json"
    saved = ReloadState.model_validate_json(path.read_text())
    assert saved.conversation_id == user.conversation_id
    assert any("hello Jarvis" in line for line in saved.mind.lines)
    assert any("Hello Alex." in line for line in saved.mind.lines)

    rig.gateway.script("responder", [])
    resumed = io.StringIO()
    with (
        create_pipe_input() as pipe,
        create_app_session(input=pipe, output=PlainTextOutput(resumed)),
    ):
        run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
        await until(
            lambda: len(rig.brains) == 2 and len(rig.buses) == 2 and rig.gateway.opens, app=run
        )
        events = rig.buses[1].events
        await until(lambda: of_type(events, ConversationStarted), app=run)
        await until(lambda: "Jarvis: Hello Alex." in resumed.getvalue(), app=run)
        assert "You: hello Jarvis" in resumed.getvalue()
        assert not path.exists()
        assert [e.conversation_id for e in of_type(events, ConversationStarted)] == [
            user.conversation_id
        ]
        assert rig.brains[1].snapshot().lines == saved.mind.lines
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert [e.conversation_id for e in of_type(events, ConversationEnded)] == [user.conversation_id]


async def test_a_failing_preflight_keeps_the_running_jarvis_and_shows_the_error(
    config: JarvisConfig, rig: SimpleNamespace, reloads: SimpleNamespace
):
    script_reload_roles(rig)
    reloads.errors.append("SyntaxError: invalid syntax")
    out = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=PlainTextOutput(out)):
        run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2, app=run)
        reloads.requests.put_nowait(None)
        await until(
            lambda: "Reload cancelled: SyntaxError: invalid syntax" in out.getvalue(), app=run
        )
        assert not run.done()
        assert not (config.paths.data_dir / "run" / "reload.json").exists()
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert len(of_type(events, ConversationEnded)) == 1


async def test_a_run_has_one_owner_of_the_notes(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    built: list[Notes] = []
    build = Notes.__init__

    def record(self, *args, **kwargs):
        built.append(self)
        build(self, *args, **kwargs)

    monkeypatch.setattr(Notes, "__init__", record)
    rig.gateway.script("responder")
    with (
        create_pipe_input() as pipe,
        create_app_session(input=pipe, output=PlainTextOutput(io.StringIO())),
    ):
        run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert len(built) == 1
