import asyncio
import io
import json
import os
import termios
import threading
import time
import tty
from collections.abc import Callable
from functools import partial, partialmethod
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import jarvis_app
from jarvis.app.jarvis_app import JarvisApp
from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_store import ReloadStore
from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.character import Character
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    ConversationEnded,
    ConversationStarted,
    Event,
    MaintenanceFinished,
    SystemStatusChanged,
    TurnRecorded,
    UserTextSubmitted,
    WorkerEvent,
)
from jarvis.contracts.records.worker_task_record import WorkerTaskRecord
from jarvis.lexicon.ordinary_words import VOCABULARY
from jarvis.memory import MemoryStore, database
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.speech import SpeechOutput, speech_output
from jarvis.speech.audio_player import AudioPlayer
from jarvis.turns import proposal_gate
from jarvis.ui import TerminalUI, terminal_ui
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.workers import WorkerPool
from tests.app.test_reload_store import state as saved_state
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_sdk_session import Hold
from tests.lessons.samples import capture
from tests.memory.samples import turn
from tests.sleep.samples import extraction, seed, verdicts
from tests.sleep.samples import reply as json_reply
from tests.speech.fakes import FakeEngine, FakeStream, recording_factory
from tests.workers.samples import ANSWER, answer_reply

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)
LOAD_S = 0.2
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
            self.lexicon = kwargs["lexicon"]
            self.frames = args[5]
            rig.brains.append(self)

    monkeypatch.setattr(jarvis_app, "EventBus", RecordingBus)
    monkeypatch.setattr(jarvis_app, "Brain", RecordingBrain)
    monkeypatch.setattr(jarvis_app, "ClaudeGateway", lambda *args: rig.gateway)
    monkeypatch.setattr(jarvis_app, "Embedder", lambda *args: AppEmbedder())
    return rig


async def until(condition: Callable[[], bool], timeout: float = 15.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition unmet before the timeout"
        await asyncio.sleep(0.01)


def of_type[T: Event](events: list[Event], kind: type[T]) -> list[T]:
    return [event for event in events if isinstance(event, kind)]


async def test_text_mode_answers_raises_a_worker_result_and_maintains_on_exit(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(proposal_gate, "WORKER_IDLE_S", 0.05)
    rig.gateway.script("responder", [TextDelta(text="Hello "), TextDelta(text="Denis."), RESULT])
    rig.gateway.script("voice", [TextDelta(text="Hello Denis."), RESULT])
    rig.gateway.script("worker", answer_reply())
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    out = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=PlainTextOutput(out)):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2)
        start_task = rig.brains[0].tools.tools[0]
        result = await start_task.handler(
            {"question": "What is ambiguity aversion?", "effort": "low", "kind": "answer"}
        )
        assert "effort low" in result["content"][0]["text"]
        await until(lambda: len(of_type(events, TurnRecorded)) == 3)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0

    user, reply, delivered = (event.record for event in of_type(events, TurnRecorded))
    assert (user.speaker, user.channel, user.text) == ("user", "text", "hello Jarvis")
    assert (reply.speaker, reply.text) == ("assistant", "Hello Denis.")
    done = [event for event in of_type(events, WorkerEvent) if event.status == "done"]
    assert done[0].origin_turn_id == user.turn_id
    assert (delivered.text, delivered.end_of_turn_mode) == (ANSWER["speech"], "proactive")
    assert delivered.task_id == done[0].task_id
    printed = out.getvalue()
    assert printed.index("Jarvis: Hello Denis.") < printed.index(f"Jarvis: {ANSWER['speech']}")
    ended = of_type(events, ConversationEnded)
    assert [event.conversation_id for event in ended] == [user.conversation_id]
    finished = of_type(events, MaintenanceFinished)
    assert {(event.role, event.job_id) for event in finished} == {
        ("sleep_agent", user.conversation_id),
        ("lessons", user.conversation_id),
    }
    assert events.index(ended[0]) < min(events.index(event) for event in finished)
    roles = [open_["role"] for open_ in rig.gateway.opens]
    assert sorted(roles) == ["lessons", "responder", "sleep_agent", "verifier", "voice", "worker"]


async def test_ctrl_d_during_speech_and_a_running_worker_leaves_only_the_final_line(
    config: JarvisConfig,
    rig: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
):
    monkeypatch.setattr(jarvis_app, "WORKER_GRACE_S", 0.2)
    monkeypatch.setattr(terminal_ui.sys.stdout, "isatty", lambda: True)
    headless = partialmethod(JarvisTui.run_async, headless=True, size=(130, 42))
    monkeypatch.setattr(JarvisTui, "run_async", headless)
    uis: list[TerminalUI] = []

    class RecordingUI(TerminalUI):
        def __init__(self, *args):
            super().__init__(*args)
            uis.append(self)

    monkeypatch.setattr(jarvis_app, "TerminalUI", RecordingUI)
    rig.gateway.script("responder", [TextDelta(text="It shows the pattern. "), Hold()])
    rig.gateway.script("voice", [TextDelta(text="It shows the pattern."), RESULT])
    rig.gateway.script("worker", [Hold()])
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
    await until(lambda: rig.brains and rig.gateway.opens and uis)
    tui = uis[0]._view
    assert isinstance(tui, JarvisTui)
    await until(lambda: tui.is_running and tui.plate.is_mounted)
    rig.buses[0].publish(UserTextSubmitted(ts=time.time(), text="hello Jarvis"))
    await until(lambda: any(line.startswith("Jarvis: It shows") for line in tui.transcript.printed))
    await rig.brains[0].tools.tools[0].handler(
        {"question": "What is ambiguity aversion?", "effort": "low", "kind": "answer"}
    )
    events = rig.buses[0].events
    await until(lambda: any(e.status == "running" for e in of_type(events, WorkerEvent)))
    await tui.run_action("quit")
    assert await asyncio.wait_for(run, 30.0) == 0

    out, err = capfd.readouterr()
    assert (out, err) == ("Jarvis stopped; the conversation is saved.\n", "")
    replies = [e.record for e in of_type(events, TurnRecorded) if e.record.speaker == "assistant"]
    assert replies[-1].was_interrupted


def settled(mode: list) -> list:
    """Returns a terminal mode without the kernel-managed PENDIN flag."""
    return [*mode[:3], mode[3] & ~termios.PENDIN, *mode[4:]]


async def test_cancelling_the_shutdown_restores_fd_2_and_the_terminal_mode(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    master, slave = os.openpty()
    stdin = os.fdopen(slave, "r")
    mode = termios.tcgetattr(slave)
    before = os.fstat(2).st_ino
    monkeypatch.setattr(terminal_ui.sys, "__stdin__", stdin)
    monkeypatch.setattr(terminal_ui.sys.stdout, "isatty", lambda: True)
    headless = partialmethod(JarvisTui.run_async, headless=True, size=(130, 42))
    monkeypatch.setattr(JarvisTui, "run_async", headless)
    uis: list[TerminalUI] = []

    class RecordingUI(TerminalUI):
        def __init__(self, *args):
            super().__init__(*args)
            uis.append(self)

    monkeypatch.setattr(jarvis_app, "TerminalUI", RecordingUI)
    stores: list[MemoryStore] = []
    open_store = MemoryStore.open

    async def recording_open(self):
        stores.append(self)
        await open_store(self)

    monkeypatch.setattr(MemoryStore, "open", recording_open)
    rig.gateway.script("responder", [TextDelta(text="Hello Denis."), RESULT])
    rig.gateway.script("voice", [TextDelta(text="Hello Denis."), RESULT])
    rig.gateway.script("sleep_agent", [Hold()])
    run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
    await until(lambda: rig.brains and uis)
    tui = uis[0]._view
    await until(lambda: tui.is_running and tui.plate.is_mounted)
    tty.setraw(slave)
    rig.buses[0].publish(UserTextSubmitted(ts=time.time(), text="hello Jarvis"))
    events = rig.buses[0].events
    await until(lambda: len(of_type(events, TurnRecorded)) == 2)
    await tui.run_action("quit")
    await until(lambda: of_type(events, ConversationEnded) and tui.state.closing)
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    try:
        assert run.cancelled()
        assert os.fstat(2).st_ino == before
        assert settled(termios.tcgetattr(slave)) == settled(mode)
        assert uis[0]._app_run is not None and uis[0]._app_run.done()
    finally:
        await stores[0].close()
        stdin.close()
        os.close(master)


async def test_startup_recovers_conversations_awaiting_maintenance(
    config: JarvisConfig, rig: SimpleNamespace
):
    bus = EventBus(asyncio.get_running_loop())
    store = MemoryStore(config, bus, FakeEmbedder())
    await store.open()
    now = time.time() - 3600
    await seed(store, [turn("T-1", "C-old", now, "I like short answers.", speaker="user")])
    await store.close()
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(
            lambda: rig.buses and len(of_type(rig.buses[0].events, MaintenanceFinished)) == 2
        )
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    finished = of_type(rig.buses[0].events, MaintenanceFinished)
    assert {(event.role, event.job_id) for event in finished} == {
        ("sleep_agent", "C-old"),
        ("lessons", "C-old"),
    }
    assert of_type(rig.buses[0].events, ConversationEnded) == []


async def test_startup_closes_and_maintains_an_orphaned_conversation(
    config: JarvisConfig, rig: SimpleNamespace
):
    bus = EventBus(asyncio.get_running_loop())
    store = MemoryStore(config, bus, FakeEmbedder())
    await store.open()
    now = time.time() - 3600
    await store.conversations.open("C-orphan", now)
    await store.turns.append(turn("T-1", "C-orphan", now, "I like short answers.", speaker="user"))
    await store.close()
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(
            lambda: rig.buses and len(of_type(rig.buses[0].events, MaintenanceFinished)) == 2
        )
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    finished = of_type(rig.buses[0].events, MaintenanceFinished)
    assert {(event.role, event.job_id) for event in finished} == {
        ("sleep_agent", "C-orphan"),
        ("lessons", "C-orphan"),
    }


class FakeDevice:
    """Stand-in for speech input, speech output and vision that records its stop in `stopped`."""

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

    def latest_state(self):
        """Returns None."""

    def recent_frames(self, n: int) -> list:
        """Returns no frames."""
        return []

    def ensure(self):
        """Does nothing."""


class FailingController:
    """Stand-in for `TurnController` whose barge-in raises."""

    state = "idle"

    def __init__(self, *args):
        pass

    async def run(self, opened: asyncio.Event):
        """Waits until cancelled."""
        await asyncio.Event().wait()

    async def barge_in(self, source: str):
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

    monkeypatch.setattr(jarvis_app, "SpeechInput", lambda *args: FakeDevice("speech_in", stopped))
    monkeypatch.setattr(jarvis_app, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped))
    monkeypatch.setattr(jarvis_app, "VisionService", lambda *args: FakeDevice("vision", stopped))
    monkeypatch.setattr(jarvis_app, "VisionModelFiles", lambda *args: FakeDevice("files", stopped))
    monkeypatch.setattr(jarvis_app, "SmartTurnModel", lambda *args: object())
    monkeypatch.setattr(jarvis_app, "TurnController", FailingController)
    monkeypatch.setattr(WorkerPool, "close", fail)
    monkeypatch.setattr(Brain, "close", fail)
    monkeypatch.setattr(MemoryStore, "close", record_database)
    vision = config.vision.model_copy(update={"enabled": True})
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config.model_copy(update={"vision": vision}), "voice", False, vision=True)
        run = asyncio.create_task(app.run())
        await until(lambda: len(rig.gateway.opens) == 2)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert stopped == ["vision", "speech_out", "speech_in", "database"]


class FailingCamera(FakeDevice):
    """Stand-in for vision whose start raises, as a camera that fails to open."""

    async def start(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("camera failed to open")


async def test_startup_failure_shuts_down_every_started_component(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    stopped: list[str] = []
    close_brain = Brain.close
    close_database = MemoryStore.close

    async def record_brain(self):
        await close_brain(self)
        stopped.append("brain")

    async def record_database(self):
        await close_database(self)
        stopped.append("database")

    monkeypatch.setattr(jarvis_app, "SpeechInput", lambda *args: FakeDevice("speech_in", stopped))
    monkeypatch.setattr(jarvis_app, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped))
    monkeypatch.setattr(jarvis_app, "VisionService", lambda *args: FailingCamera("vision", stopped))
    monkeypatch.setattr(jarvis_app, "VisionModelFiles", lambda *args: FakeDevice("files", stopped))
    monkeypatch.setattr(jarvis_app, "SmartTurnModel", lambda *args: object())
    monkeypatch.setattr(Brain, "close", record_brain)
    monkeypatch.setattr(MemoryStore, "close", record_database)
    vision = config.vision.model_copy(update={"enabled": True})
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config.model_copy(update={"vision": vision}), "voice", False, vision=True)
        with pytest.raises(RuntimeError, match="camera failed to open"):
            await asyncio.wait_for(app.run(), 10.0)
    assert stopped == ["brain", "vision", "speech_out", "speech_in", "database"]
    assert len(rig.gateway.opens) == 2
    assert all(session.closed for session in rig.gateway.sessions)
    failed = [
        event.status
        for event in of_type(rig.buses[0].events, SystemStatusChanged)
        if event.status.status == "failed"
    ]
    assert [(status.system, status.detail) for status in failed] == [
        ("speaker_embedder", "model file absent; every speaker is the owner, assumed"),
        ("vision", "camera failed to open"),
    ]


class MicUnavailable(FakeDevice):
    """Stand-in for speech input whose open raises, as a microphone that fails to open."""

    def open(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("mic unavailable")


async def test_a_failing_microphone_open_cancels_controller_and_seed(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    controller_tasks: list[asyncio.Task] = []
    seeding_tasks: list[asyncio.Task] = []

    class WaitingController:
        """Stand-in for `TurnController` that records its run task and waits for cancellation."""

        def __init__(self, *args):
            pass

        async def run(self, opened: asyncio.Event):
            controller_tasks.append(asyncio.current_task())
            await asyncio.Event().wait()

        async def barge_in(self, source: str):
            """Does nothing."""

    async def seed_until_cancelled(self):
        seeding_tasks.append(asyncio.current_task())
        await asyncio.Event().wait()

    monkeypatch.setattr(jarvis_app, "SpeechInput", lambda *args: MicUnavailable("speech_in", []))
    monkeypatch.setattr(jarvis_app, "SpeechOutput", lambda *args: FakeDevice("speech_out", []))
    monkeypatch.setattr(jarvis_app, "SmartTurnModel", lambda *args: object())
    monkeypatch.setattr(jarvis_app, "TurnController", WaitingController)
    monkeypatch.setattr(Character, "seed", seed_until_cancelled)
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config, "voice", False)
        with pytest.raises(RuntimeError, match="mic unavailable"):
            await asyncio.wait_for(app.run(), 10.0)
    assert controller_tasks and controller_tasks[0].cancelled()
    assert seeding_tasks and seeding_tasks[0].cancelled()


async def test_database_open_failure_stops_the_db_thread(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    def failing_load(connection):
        raise RuntimeError("sqlite-vec failed to load")

    monkeypatch.setattr(database.sqlite_vec, "load", failing_load)
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config, "text", heartbeat=False)
        with pytest.raises(RuntimeError, match="sqlite-vec failed to load"):
            await asyncio.wait_for(app.run(), 10.0)
    assert [t.name for t in threading.enumerate() if t.name.startswith("db")] == []
    assert rig.gateway.opens == []


class SlowEngine(FakeEngine):
    """`FakeEngine` whose load takes `LOAD_S`."""

    def load(self) -> None:
        """Sleeps `LOAD_S`, then records the loading thread."""
        time.sleep(LOAD_S)
        super().load()


async def test_a_load_failing_after_speech_output_closes_it(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    streams: list[FakeStream] = []
    stopped: list[str] = []
    order: list[str] = []

    class RecordingSpeechOutput(SpeechOutput):
        async def start(self) -> None:
            await super().start()
            order.append("started")

        async def close(self) -> None:
            order.append("close")
            await super().close()

    monkeypatch.setattr(jarvis_app, "SpeechOutput", RecordingSpeechOutput)
    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": SlowEngine})
    monkeypatch.setattr(
        speech_output,
        "AudioPlayer",
        lambda device, blocksize, bus, loop, factory: AudioPlayer(
            device, blocksize, bus, loop, recording_factory(streams)
        ),
    )
    monkeypatch.setattr(jarvis_app, "SpeechInput", lambda *args: FakeDevice("speech_in", stopped))
    monkeypatch.setattr(jarvis_app, "VisionService", lambda *args: FailingCamera("vision", stopped))
    monkeypatch.setattr(jarvis_app, "VisionModelFiles", lambda *args: FakeDevice("files", stopped))
    monkeypatch.setattr(jarvis_app, "SmartTurnModel", lambda *args: object())
    vision = config.vision.model_copy(update={"enabled": True})
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config.model_copy(update={"vision": vision}), "voice", False, vision=True)
        with pytest.raises(RuntimeError, match="camera failed to open"):
            await asyncio.wait_for(app.run(), 10.0)
    assert order == ["started", "close"]
    assert [(stream.started, stream.closed) for stream in streams] == [(True, True)]
    jarvis_threads = ("stt", "tts", "vision", "db")
    assert [t.name for t in threading.enumerate() if t.name.startswith(jarvis_threads)] == []
    assert len(rig.gateway.opens) == 2
    assert all(session.closed for session in rig.gateway.sessions)


async def run_voice_app(config: JarvisConfig, rig: SimpleNamespace, monkeypatch, vision: bool):
    stopped: list[str] = []
    rig.speech_inputs = []
    rig.cameras = []

    def speech_input(*args):
        rig.speech_inputs.append(args)
        return FakeDevice("speech_in", stopped)

    def camera(*args):
        rig.cameras.append(args)
        return FakeDevice("vision", stopped)

    monkeypatch.setattr(jarvis_app, "SpeechInput", speech_input)
    monkeypatch.setattr(jarvis_app, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped))
    monkeypatch.setattr(jarvis_app, "VisionService", camera)
    monkeypatch.setattr(jarvis_app, "VisionModelFiles", lambda *args: FakeDevice("files", stopped))
    monkeypatch.setattr(jarvis_app, "SmartTurnModel", lambda *args: object())
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config, "voice", False, vision=vision)
        run = asyncio.create_task(app.run())
        await until(lambda: len(rig.gateway.opens) == 2)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0


async def test_speech_input_and_brain_share_one_lexicon_and_the_camera_stays_off(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    await run_voice_app(config, rig, monkeypatch, vision=False)
    brain = rig.brains[0]
    assert brain.lexicon.matcher in rig.speech_inputs[0]
    assert brain.frames is None
    assert rig.cameras == []
    events = rig.buses[0].events
    assert systems(events, "loading") == [
        "database",
        "speaker_embedder",
        "lexicon",
        "people",
        "vad",
        "smart_turn",
        "parakeet",
        "pocket_tts",
        "embedder",
        "mind",
        "voice",
        "input",
        "microphone",
    ]
    ready = systems(events, "ready")
    rounds = [{"database"}, {"lexicon", "people", "vad", "smart_turn"}]
    rounds += [{"parakeet", "pocket_tts", "embedder", "mind", "voice"}, {"input"}, {"microphone"}]
    starts = [0, 1, 5, 10, 11]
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
    rig.gateway.script("responder", [TextDelta(text="Hello Denis."), RESULT])
    rig.gateway.script("voice", [TextDelta(text="Hello Denis."), RESULT])
    release = asyncio.Event()
    open_session = rig.gateway.open

    async def held_voice(role, *args, **kwargs):
        if role == "voice":
            await release.wait()
        return await open_session(role, *args, **kwargs)

    rig.gateway.open = held_voice
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.buses and "voice" in systems(rig.buses[0].events, "loading"))
        events = rig.buses[0].events
        pipe.send_text("hello Jarvis\r")
        await until(lambda: of_type(events, UserTextSubmitted))
        await asyncio.sleep(0.3)
        assert of_type(events, TurnRecorded) == []
        assert "input" not in systems(events, "ready")
        release.set()
        await until(lambda: len(of_type(events, TurnRecorded)) == 2)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    user = of_type(events, TurnRecorded)[0].record
    assert (user.speaker, user.text) == ("user", "hello Jarvis")
    ready = systems(events, "ready")
    assert ready[0] == "database"
    assert set(ready[1:3]) == {"lexicon", "people"}
    assert set(ready[3:5]) == {"embedder", "mind"}
    assert ready[5:] == ["voice", "input"]
    assert systems(events, "closed") == [
        "background",
        "input",
        "workers",
        "mind",
        "maintenance",
        "database",
    ]


async def test_an_override_enabling_vision_constructs_no_vision_service(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    vision = config.vision.model_copy(update={"enabled": True})
    await run_voice_app(config.model_copy(update={"vision": vision}), rig, monkeypatch, False)
    assert rig.cameras == []
    assert rig.brains[0].frames is None


@pytest.fixture
def runners(monkeypatch: pytest.MonkeyPatch) -> list[SimpleNamespace]:
    runners: list[SimpleNamespace] = []

    class RecordingRunner:
        def __init__(self, config, bus, kv, jobs, now, weekly_at, ready):
            runners.append(SimpleNamespace(jobs=jobs, weekly_at=weekly_at))

        async def run(self):
            await asyncio.Event().wait()

        async def drain_end(self):
            """Does nothing."""

    monkeypatch.setattr(jarvis_app, "MaintenanceRunner", RecordingRunner)
    return runners


def names(jobs: list) -> list[str]:
    return [job.func.__name__ if isinstance(job, partial) else job.__qualname__ for job in jobs]


async def test_the_runner_gets_every_tier_s_jobs(
    config: JarvisConfig, rig: SimpleNamespace, runners: list[SimpleNamespace]
):
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.gateway.opens)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    jobs = runners[0].jobs
    assert [job.__qualname__ for _, job in jobs.end] == [
        "SleepAgent.ingest",
        "LessonsConsolidator.capture",
        "Character.appraise",
    ]
    assert names(jobs.light) == ["GistLightPass.run", "Lexicon.curate"]
    assert names(jobs.long) == ["MaintenanceJobs.drain_end", "GistLongPass.run"]
    assert names(jobs.daily) == [
        "MaintenanceJobs.drain_end",
        "DailyPass.run",
        "TurnCalibrator.run",
        "MaintenanceJobs.retire_guests",
        "IdentityPass.run",
        "Lexicon.harvest",
        "Character.duel",
        "Character.accumulate",
        "Character.export",
        "CorePass.run",
    ]
    assert jobs.long[0] == jobs.drain_end and jobs.daily[0] == jobs.drain_end
    assert names(jobs.weekly) == ["_after"]
    assert jobs.weekly[0].args[1].__qualname__ == "Character.weekly"
    assert runners[0].weekly_at == "Sun 05:00"


async def test_a_conversation_left_pending_by_a_failed_pass_is_processed_by_the_next_long_pass(
    config: JarvisConfig,
    rig: SimpleNamespace,
    runners: list[SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
):
    appraised: list[str] = []

    async def appraise(self, conversation_id: str):
        appraised.append(conversation_id)

    monkeypatch.setattr(Character, "appraise", appraise)
    bus = EventBus(asyncio.get_running_loop())
    store = MemoryStore(config, bus, FakeEmbedder())
    await store.open()
    await seed(store, [turn("T-1", "C-old", time.time() - 3600, "Short answers.", speaker="user")])
    await store.close()
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    rig.gateway.script("sleep_agent", json_reply({"episode": None}))
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.gateway.opens)
        jobs = runners[0].jobs
        events = rig.buses[0].events
        await jobs.drain_end()
        finished = {(event.role, event.job_id) for event in of_type(events, MaintenanceFinished)}
        assert finished == {("lessons", "C-old")}
        assert appraised == []
        await jobs.long[0]()
        finished = {(event.role, event.job_id) for event in of_type(events, MaintenanceFinished)}
        assert finished == {("lessons", "C-old"), ("sleep_agent", "C-old")}
        assert appraised == ["C-old"]
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0


@pytest.fixture
def reloads(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    reloads = SimpleNamespace(requests=asyncio.Queue(), errors=[])

    async def check() -> str | None:
        return reloads.errors.pop(0) if reloads.errors else None

    async def wait_reload(self):
        await reloads.requests.get()

    monkeypatch.setattr(TerminalUI, "wait_reload", wait_reload)
    monkeypatch.setattr(jarvis_app, "ReloadPreflight", lambda path: SimpleNamespace(check=check))
    return reloads


def script_reload_roles(rig: SimpleNamespace):
    rig.gateway.script("responder", [TextDelta(text="Hello "), TextDelta(text="Denis."), RESULT])
    rig.gateway.script("voice", [TextDelta(text="Hello Denis."), RESULT])
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))


async def test_a_reload_saves_the_state_and_the_next_start_resumes_the_conversation(
    config: JarvisConfig, rig: SimpleNamespace, reloads: SimpleNamespace
):
    script_reload_roles(rig)
    out = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=PlainTextOutput(out)):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2)
        reloads.requests.put_nowait(None)
        assert await asyncio.wait_for(run, 10.0) == jarvis_app.RELOAD_CODE
    user = of_type(events, TurnRecorded)[0].record
    assert of_type(events, ConversationEnded) == []
    assert of_type(events, MaintenanceFinished) == []
    path = config.paths.data_dir / "run" / "reload.json"
    saved = ReloadState.model_validate_json(path.read_text())
    assert saved.conversation_id == user.conversation_id
    assert any("hello Jarvis" in line for line in saved.mind.lines)
    assert any("Hello Denis." in line for line in saved.voice.lines)

    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    resumed = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(
        input=pipe, output=PlainTextOutput(resumed)
    ):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: len(rig.brains) == 2 and len(rig.buses) == 2 and rig.gateway.opens)
        events = rig.buses[1].events
        await until(lambda: of_type(events, ConversationStarted))
        await until(lambda: "Jarvis: Hello Denis." in resumed.getvalue())
        assert "You: hello Jarvis" in resumed.getvalue()
        assert not path.exists()
        assert [e.conversation_id for e in of_type(events, ConversationStarted)] == [
            user.conversation_id
        ]
        assert rig.brains[1].snapshot()[0].lines == saved.mind.lines
        assert rig.brains[1].snapshot()[1].lines == saved.voice.lines
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert [e.conversation_id for e in of_type(events, ConversationEnded)] == [
        user.conversation_id
    ]


async def test_a_reload_saves_the_running_tasks_without_the_worker_grace(
    config: JarvisConfig,
    rig: SimpleNamespace,
    reloads: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
):
    request = saved_state().tasks[0]
    record = WorkerTaskRecord(
        **request.model_dump(),
        status="running",
        started_ts=1.0,
        finished_ts=None,
        speech=None,
        detail=None,
        sources=[],
        cost_usd=None,
        error=None,
        injected_ids=[],
    )

    async def close(self):
        return None

    monkeypatch.setattr(jarvis_app, "WORKER_GRACE_S", 60.0)
    monkeypatch.setattr(WorkerPool, "running", lambda self: [record])
    monkeypatch.setattr(WorkerPool, "close", close)
    script_reload_roles(rig)
    with create_pipe_input() as pipe, create_app_session(
        input=pipe, output=PlainTextOutput(io.StringIO())
    ):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens)
        reloads.requests.put_nowait(None)
        assert await asyncio.wait_for(run, 10.0) == jarvis_app.RELOAD_CODE
    path = config.paths.data_dir / "run" / "reload.json"
    assert ReloadState.model_validate_json(path.read_text()).tasks == [request]


async def test_the_next_start_submits_the_saved_tasks_again(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    submitted = []

    async def submit(self, request):
        submitted.append(request)

    monkeypatch.setattr(WorkerPool, "submit", submit)
    saved = saved_state(saved_ts=time.time())
    ReloadStore(config.paths.data_dir / "run" / "reload.json").save(saved)
    rig.gateway.script("responder", [])
    rig.gateway.script("voice")
    with create_pipe_input() as pipe, create_app_session(
        input=pipe, output=PlainTextOutput(io.StringIO())
    ):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: submitted)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert submitted == saved.tasks


async def test_a_failing_preflight_keeps_the_running_jarvis_and_shows_the_error(
    config: JarvisConfig, rig: SimpleNamespace, reloads: SimpleNamespace
):
    script_reload_roles(rig)
    reloads.errors.append("SyntaxError: invalid syntax")
    out = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=PlainTextOutput(out)):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2)
        reloads.requests.put_nowait(None)
        await until(lambda: "Reload cancelled: SyntaxError: invalid syntax" in out.getvalue())
        assert not run.done()
        assert not (config.paths.data_dir / "run" / "reload.json").exists()
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert len(of_type(events, ConversationEnded)) == 1
