import asyncio
import io
import json
import threading
import time
from collections.abc import Callable
from functools import partial, partialmethod
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import (
    app_lifecycle,
    core_builder,
    jarvis_app,
    maintenance_builder,
    mind_builder,
    voice_builder,
)
from jarvis.app.jarvis_app import JarvisApp
from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_store import ReloadStore
from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.character import Character
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    ClauseStarted,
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
from jarvis.workers.task_worker import TaskWorker
from tests.app.test_reload_store import state as saved_state
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_sdk_session import Hold
from tests.lessons.samples import capture
from tests.memory.samples import turn
from tests.sleep.samples import extraction, seed, verdicts
from tests.sleep.samples import reply as json_reply
from tests.speech.fakes import FakeEngine, FakeStream, recording_factory
from tests.turns.fakes import drain
from tests.workers.samples import ANSWER, answer_reply

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)
RELEASE = threading.Event()
PASSES = 8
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
    rig.gateway.script("reflect", *[[TextDelta(text="Nothing to pass."), RESULT]] * PASSES)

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

    async def no_survey(self, submit):
        """Keeps the startup survey out of a run whose Claude gateway answers from a script."""

    monkeypatch.setattr(core_builder, "EventBus", RecordingBus)
    monkeypatch.setattr(mind_builder, "Brain", RecordingBrain)
    monkeypatch.setattr(core_builder, "ClaudeGateway", lambda *args, **kwargs: rig.gateway)
    monkeypatch.setattr(core_builder, "Embedder", lambda *args: AppEmbedder())
    monkeypatch.setattr(mind_builder.PlaceBook, "survey_if_empty", no_survey)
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


async def test_text_mode_answers_raises_a_worker_result_and_maintains_on_exit(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(proposal_gate, "WORKER_IDLE_S", 0.05)
    rig.gateway.script(
        "responder",
        [TextDelta(text="Hello "), TextDelta(text="Denis."), RESULT],
        [TextDelta(text=ANSWER["speech"]), RESULT],
    )
    rig.gateway.script("worker", answer_reply())
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    out = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=PlainTextOutput(out)):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2, app=run)
        start_task = rig.brains[0].tools.tools[0]
        result = await start_task.handler(
            {
                "said": "hello Jarvis",
                "question": "What is ambiguity aversion?",
                "done_when": "the definition",
                "effort": "low",
                "model": "sonnet",
            }
        )
        assert "effort low" in result["content"][0]["text"]
        await until(lambda: len(of_type(events, TurnRecorded)) == 3, app=run)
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
    finished = [
        event for event in of_type(events, MaintenanceFinished)
        if event.job_id == user.conversation_id
    ]
    assert {(event.role, event.job_id) for event in finished} == {
        ("sleep_agent", user.conversation_id),
        ("lessons", user.conversation_id),
    }
    assert events.index(ended[0]) < min(events.index(event) for event in finished)
    roles = [open_["role"] for open_ in rig.gateway.opens]
    assert sorted(roles) == ["lessons", "reflect", "responder", "sleep_agent", "verifier", "worker"]


async def test_ctrl_d_during_speech_and_a_running_worker_leaves_only_the_final_line(
    config: JarvisConfig,
    rig: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
):
    monkeypatch.setattr(app_lifecycle, "WORKER_GRACE_S", 0.02)
    monkeypatch.setattr(terminal_ui.sys.stdout, "isatty", lambda: True)
    headless = partialmethod(JarvisTui.run_async, headless=True, size=(130, 42))
    monkeypatch.setattr(JarvisTui, "run_async", headless)
    uis: list[TerminalUI] = []

    class RecordingUI(TerminalUI):
        def __init__(self, *args):
            super().__init__(*args)
            uis.append(self)

    monkeypatch.setattr(voice_builder, "TerminalUI", RecordingUI)
    rig.gateway.script("responder", [TextDelta(text="It shows the pattern. "), Hold()])
    rig.gateway.script("worker", [Hold()])
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
    await until(lambda: rig.brains and rig.gateway.opens and uis, app=run)
    tui = uis[0]._view
    assert isinstance(tui, JarvisTui)
    await until(lambda: tui.is_running and tui.plate.is_mounted, app=run)
    rig.buses[0].publish(UserTextSubmitted(ts=time.time(), text="hello Jarvis"))
    await until(
        lambda: any(
            event.text.startswith("It shows")
            for event in of_type(rig.buses[0].events, ClauseStarted)
        ),
        app=run,
    )
    await rig.brains[0].tools.tools[0].handler(
        {
            "said": "hello Jarvis",
            "question": "What is ambiguity aversion?",
            "done_when": "the definition",
            "effort": "low",
            "model": "sonnet",
        }
    )
    events = rig.buses[0].events
    await until(lambda: any(e.status == "running" for e in of_type(events, WorkerEvent)), app=run)
    await tui.run_action("quit")
    assert await asyncio.wait_for(run, 30.0) == 0

    out, err = capfd.readouterr()
    assert (out, err) == ("Jarvis stopped; the conversation is saved.\n", "")
    replies = [e.record for e in of_type(events, TurnRecorded) if e.record.speaker == "assistant"]
    assert replies[-1].was_interrupted


async def test_startup_closes_orphans_and_maintains_every_conversation_awaiting_it(
    config: JarvisConfig, rig: SimpleNamespace
):
    bus = EventBus(asyncio.get_running_loop())
    store = MemoryStore(config, bus, FakeEmbedder())
    await store.open()
    now = time.time() - 3600
    old = now - 3600
    await seed(store, [turn("T-1", "C-old", old, "I like short answers.", speaker="user")])
    await store.conversations.open("C-orphan", now)
    await store.turns.append(turn("T-2", "C-orphan", now, "I like short answers.", speaker="user"))
    await store.close()
    rig.gateway.script("responder", [])
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    rig.gateway.script("lessons", json_reply(capture()))
    expected = {
        ("sleep_agent", "C-old"),
        ("lessons", "C-old"),
        ("sleep_agent", "C-orphan"),
        ("lessons", "C-orphan"),
    }
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(
            lambda: rig.buses
            and expected
            <= {
                (event.role, event.job_id)
                for event in of_type(rig.buses[0].events, MaintenanceFinished)
            },
            app=run,
        )
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    events = rig.buses[0].events
    awaiting = {
        (event.role, event.job_id)
        for event in of_type(events, MaintenanceFinished)
        if event.job_id in ("C-old", "C-orphan")
    }
    assert awaiting == expected
    assert "C-old" not in [event.conversation_id for event in of_type(events, ConversationEnded)]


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

    def __init__(self, *args, **kwargs):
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

    monkeypatch.setattr(
        voice_builder, "SpeechInput", lambda *args: FakeDevice("speech_in", stopped)
    )
    monkeypatch.setattr(
        voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped)
    )
    monkeypatch.setattr(mind_builder, "VisionService", lambda *args: FakeDevice("vision", stopped))
    monkeypatch.setattr(
        app_lifecycle, "VisionModelFiles", lambda *args: FakeDevice("files", stopped)
    )
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    monkeypatch.setattr(voice_builder, "TurnController", FailingController)
    monkeypatch.setattr(WorkerPool, "close", fail)
    monkeypatch.setattr(Brain, "close", fail)
    monkeypatch.setattr(MemoryStore, "close", record_database)
    vision = config.vision.model_copy(update={"enabled": True})
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config.model_copy(update={"vision": vision}), "voice", False, vision=True)
        run = asyncio.create_task(app.run())
        await until(lambda: len(rig.gateway.opens) == 1, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert stopped == ["vision", "speech_out", "speech_in", "database"]


class FailingCamera(FakeDevice):
    """Stand-in for vision whose start raises, as a camera that fails to open."""

    async def start(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("camera failed to open")


class ReleasingCamera(FailingCamera):
    """Stand-in for vision that opens `RELEASE` as it fails to start."""

    async def start(self):
        """Sets `RELEASE`, then raises `RuntimeError`."""
        RELEASE.set()
        await super().start()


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

    monkeypatch.setattr(
        voice_builder, "SpeechInput", lambda *args: FakeDevice("speech_in", stopped)
    )
    monkeypatch.setattr(
        voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped)
    )
    monkeypatch.setattr(
        mind_builder, "VisionService", lambda *args: FailingCamera("vision", stopped)
    )
    monkeypatch.setattr(
        app_lifecycle, "VisionModelFiles", lambda *args: FakeDevice("files", stopped)
    )
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    monkeypatch.setattr(Brain, "close", record_brain)
    monkeypatch.setattr(MemoryStore, "close", record_database)
    vision = config.vision.model_copy(update={"enabled": True})
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config.model_copy(update={"vision": vision}), "voice", False, vision=True)
        with pytest.raises(RuntimeError, match="camera failed to open"):
            await asyncio.wait_for(app.run(), 10.0)
    assert stopped == ["brain", "vision", "speech_out", "speech_in", "database"]
    assert len(rig.gateway.opens) == 1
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

        def __init__(self, *args, **kwargs):
            pass

        async def run(self, opened: asyncio.Event):
            controller_tasks.append(asyncio.current_task())
            await asyncio.Event().wait()

        async def barge_in(self, source: str):
            """Does nothing."""

    async def seed_until_cancelled(self):
        seeding_tasks.append(asyncio.current_task())
        await asyncio.Event().wait()

    monkeypatch.setattr(voice_builder, "SpeechInput", lambda *args: MicUnavailable("speech_in", []))
    monkeypatch.setattr(voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", []))
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    monkeypatch.setattr(voice_builder, "TurnController", WaitingController)
    monkeypatch.setattr(Character, "seed", seed_until_cancelled)
    rig.gateway.script("responder", [])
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
    """`FakeEngine` whose load waits for `RELEASE`."""

    def load(self) -> None:
        """Waits for `RELEASE`, then records the loading thread."""
        RELEASE.wait(5.0)
        super().load()


async def test_a_load_failing_after_speech_output_closes_it(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    RELEASE.clear()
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

    monkeypatch.setattr(voice_builder, "SpeechOutput", RecordingSpeechOutput)
    monkeypatch.setattr(
        speech_output,
        "ENGINES",
        {"pocket": lambda config: SlowEngine(config.voice, config.frames_after_eos)},
    )
    monkeypatch.setattr(
        speech_output,
        "AudioPlayer",
        lambda device, blocksize, bus, loop, factory: AudioPlayer(
            device, blocksize, bus, loop, recording_factory(streams)
        ),
    )
    monkeypatch.setattr(
        voice_builder, "SpeechInput", lambda *args: FakeDevice("speech_in", stopped)
    )
    monkeypatch.setattr(
        mind_builder, "VisionService", lambda *args: ReleasingCamera("vision", stopped)
    )
    monkeypatch.setattr(
        app_lifecycle, "VisionModelFiles", lambda *args: FakeDevice("files", stopped)
    )
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    vision = config.vision.model_copy(update={"enabled": True})
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config.model_copy(update={"vision": vision}), "voice", False, vision=True)
        with pytest.raises(RuntimeError, match="camera failed to open"):
            await asyncio.wait_for(app.run(), 10.0)
    assert order == ["started", "close"]
    assert [(stream.started, stream.closed) for stream in streams] == [(True, True)]
    jarvis_threads = ("stt", "tts", "vision", "db")
    assert [t.name for t in threading.enumerate() if t.name.startswith(jarvis_threads)] == []
    assert len(rig.gateway.opens) == 1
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

    monkeypatch.setattr(voice_builder, "SpeechInput", speech_input)
    monkeypatch.setattr(
        voice_builder, "SpeechOutput", lambda *args: FakeDevice("speech_out", stopped)
    )
    monkeypatch.setattr(mind_builder, "VisionService", camera)
    monkeypatch.setattr(
        app_lifecycle, "VisionModelFiles", lambda *args: FakeDevice("files", stopped)
    )
    monkeypatch.setattr(voice_builder, "SmartTurnModel", lambda *args: object())
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        app = JarvisApp(config, "voice", False, vision=vision)
        run = asyncio.create_task(app.run())
        await until(lambda: len(rig.gateway.opens) == 1, app=run)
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
        "reflection",
        "mind",
        "input",
        "microphone",
    ]
    ready = systems(events, "ready")
    rounds = [{"database"}, {"lexicon", "people", "vad", "smart_turn"}]
    rounds += [{"parakeet", "pocket_tts", "embedder", "reflection", "mind"}]
    rounds += [{"input"}, {"microphone"}]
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
    release = asyncio.Event()
    open_session = rig.gateway.open

    async def held_mind(role, *args, **kwargs):
        if role == "responder":
            await release.wait()
        return await open_session(role, *args, **kwargs)

    rig.gateway.open = held_mind
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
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
    assert ready[0] == "database"
    assert set(ready[1:3]) == {"lexicon", "people"}
    assert set(ready[3:5]) == {"embedder", "reflection"}
    assert ready[5:] == ["mind", "input"]
    assert systems(events, "closed") == [
        "background",
        "loop_watch",
        "input",
        "workers",
        "mind",
        "maintenance",
        "reflection",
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

    monkeypatch.setattr(maintenance_builder, "MaintenanceRunner", RecordingRunner)
    return runners


def names(jobs: list) -> list[str]:
    return [job.func.__name__ if isinstance(job, partial) else job.__qualname__ for job in jobs]


async def test_the_runner_gets_every_tier_s_jobs(
    config: JarvisConfig, rig: SimpleNamespace, runners: list[SimpleNamespace]
):
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.gateway.opens, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    jobs = runners[0].jobs
    assert [job.__qualname__ for _, job in jobs.end] == [
        "SleepAgent.ingest",
        "LessonsConsolidator.capture",
        "Character.appraise",
    ]
    assert names(jobs.light) == ["GistLightPass.run", "Lexicon.curate", "UsePass.run"]
    assert names(jobs.long) == ["MaintenanceJobs.drain_end", "GistLongPass.run"]
    assert names(jobs.daily) == [
        "MaintenanceJobs.drain_end",
        "DailyPass.run",
        "LessonsConsolidator.nightly",
        "TurnCalibrator.run",
        "MaintenanceJobs.retire_guests",
        "IdentityPass.run",
        "Lexicon.harvest",
        "Character.duel",
        "Character.accumulate",
        "Character.export",
        "CorePass.run",
        "Night.pursue",
    ]
    assert jobs.long[0] == jobs.drain_end and jobs.daily[0] == jobs.drain_end
    assert names(jobs.weekly) == ["_after", "LessonsConsolidator.weekly"]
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
    rig.gateway.script("sleep_agent", json_reply({"episode": None}))
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.gateway.opens, app=run)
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
    monkeypatch.setattr(app_lifecycle, "ReloadPreflight", lambda path: SimpleNamespace(check=check))
    return reloads


def script_reload_roles(rig: SimpleNamespace):
    rig.gateway.script("responder", [TextDelta(text="Hello "), TextDelta(text="Denis."), RESULT])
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
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        pipe.send_text("hello Jarvis\r")
        events = rig.buses[0].events
        await until(lambda: len(of_type(events, TurnRecorded)) == 2, app=run)
        reloads.requests.put_nowait(None)
        assert await asyncio.wait_for(run, 10.0) == jarvis_app.RELOAD_CODE
    user = of_type(events, TurnRecorded)[0].record
    assert of_type(events, ConversationEnded) == []
    assert [
        event for event in of_type(events, MaintenanceFinished)
        if event.job_id == user.conversation_id
    ] == []
    path = config.paths.data_dir / "run" / "reload.json"
    saved = ReloadState.model_validate_json(path.read_text())
    assert saved.conversation_id == user.conversation_id
    assert any("hello Jarvis" in line for line in saved.mind.lines)
    assert any("Hello Denis." in line for line in saved.mind.lines)

    rig.gateway.script("responder", [])
    resumed = io.StringIO()
    with create_pipe_input() as pipe, create_app_session(
        input=pipe, output=PlainTextOutput(resumed)
    ):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(
            lambda: len(rig.brains) == 2 and len(rig.buses) == 2 and rig.gateway.opens, app=run
        )
        events = rig.buses[1].events
        await until(lambda: of_type(events, ConversationStarted), app=run)
        await until(lambda: "Jarvis: Hello Denis." in resumed.getvalue(), app=run)
        assert "You: hello Jarvis" in resumed.getvalue()
        assert not path.exists()
        assert [e.conversation_id for e in of_type(events, ConversationStarted)] == [
            user.conversation_id
        ]
        assert rig.brains[1].snapshot().lines == saved.mind.lines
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

    monkeypatch.setattr(app_lifecycle, "WORKER_GRACE_S", 60.0)
    monkeypatch.setattr(WorkerPool, "running", lambda self: [record])
    monkeypatch.setattr(WorkerPool, "close", close)
    script_reload_roles(rig)
    with create_pipe_input() as pipe, create_app_session(
        input=pipe, output=PlainTextOutput(io.StringIO())
    ):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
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
    with create_pipe_input() as pipe, create_app_session(
        input=pipe, output=PlainTextOutput(io.StringIO())
    ):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: submitted, app=run)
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


async def test_the_plan_f_tools_reach_the_brain(config: JarvisConfig, rig: SimpleNamespace):
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        tool_names = set(rig.brains[0].tools.names)
        assert {
            "recall_about",
            "forget",
            "restore_memory",
            "correct_memory",
            "unpin",
            "off_record",
            "trace",
            "sleep_on",
            "briefing",
            "waiting_thoughts",
        } <= tool_names
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0


async def test_the_worker_recall_reaches_the_brain_with_the_task_bands(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    workers: list[TaskWorker] = []
    build = TaskWorker.__init__

    def recording(self, *args, **kwargs):
        build(self, *args, **kwargs)
        workers.append(self)

    monkeypatch.setattr(TaskWorker, "__init__", recording)
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and workers and rig.gateway.opens, app=run)
        calls = []

        async def recall_deep(query, start, end, *, present=None, turn_text=""):
            calls.append((query, start, end, present, turn_text))
            return "[Memory]: M-1 | fact | 0 s ago | confidence 0.70 | Two urns."

        monkeypatch.setattr(rig.brains[0].context, "recall_deep", recall_deep)
        text = await workers[0]._recall(
            "urns", "2026-11-01", None, {"owner": "known"}, "How many urns?"
        )
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert text == "[Memory]: M-1 | fact | 0 s ago | confidence 0.70 | Two urns."
    assert calls == [("urns", "2026-11-01", None, {"owner": "known"}, "How many urns?")]


async def test_the_close_order_of_a_text_run(config: JarvisConfig, rig: SimpleNamespace):
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.brains and rig.gateway.opens, app=run)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    closing = [
        (event.status.system, event.status.status)
        for event in of_type(rig.buses[0].events, SystemStatusChanged)
        if event.status.status in ("closing", "closed")
    ]
    assert closing == [
        (system, phase)
        for system in (
            "background",
            "loop_watch",
            "input",
            "workers",
            "mind",
            "maintenance",
            "reflection",
            "database",
        )
        for phase in ("closing", "closed")
    ]


async def test_the_background_tasks_of_a_text_run(config: JarvisConfig, rig: SimpleNamespace):
    rig.gateway.script("responder", [])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(
            lambda: any(task.get_name() == "workers_watch" for task in asyncio.all_tasks()),
            app=run,
        )
        await drain()
        named = {
            task.get_name()
            for task in asyncio.all_tasks()
            if not task.get_name().startswith("Task-")
        }
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    assert named == {
        "controller",
        "people",
        "roster",
        "terminal",
        "reload",
        "shut_down",
        "memory",
        "loop_watch",
        "clock",
        "maintenance",
        "signals",
        "workers_idle",
        "places",
        "wikis",
        "intentions",
        "off_record",
        "night",
        "workers_watch",
    }


async def test_the_startup_rounds_of_a_voice_run(
    config: JarvisConfig, rig: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    vision = config.vision.model_copy(update={"enabled": True})
    await run_voice_app(config.model_copy(update={"vision": vision}), rig, monkeypatch, True)
    assert systems(rig.buses[0].events, "loading") == [
        "database",
        "speaker_embedder",
        "lexicon",
        "people",
        "vad",
        "smart_turn",
        "parakeet",
        "pocket_tts",
        "embedder",
        "vision",
        "reflection",
        "mind",
        "input",
        "microphone",
    ]
