import asyncio

import pytest

from jarvis.bus import EventBus
from jarvis.contracts import (
    ConversationEnded,
    ExchangeRecorded,
    SystemStatus,
    SystemStatusChanged,
    ThoughtResolved,
    TurnRecord,
    TurnRecorded,
)
from jarvis.reflection.reflection_loop import ReflectionLoop
from jarvis.reflection.reflection_session import ReflectionSession
from jarvis.reflection.room_log import RoomLog
from jarvis.reflection.task_routing import TaskRouting
from jarvis.reflection.thought_queue import ThoughtQueue
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail
from tests.reflection.fakes import (
    FakeTasks,
    FakeThoughtStore,
    record,
    thought,
    worker_event,
    worker_notice,
)
from tests.turns.fakes import drain

RESULT = RunResult(
    session_id="s-1",
    num_turns=1,
    cost_usd=0.01,
    stop_reason="end_turn",
    is_error=False,
    result="",
    context_tokens=1000,
)


class FakeSession:
    """`ReflectionSession` stand-in; a pass waits on `gate` when it is cleared."""

    def __init__(self):
        self.messages: list[str] = []
        self.notes: list[str] = []
        self.rotations = 0
        self.closed = False
        self.error: Exception | None = None
        self.gate = asyncio.Event()
        self.gate.set()
        self.cancelled = 0

    async def think(self, message: str):
        """Records the message and waits on the gate."""
        self.messages.append(message)
        try:
            await self.gate.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        if self.error is not None:
            raise self.error

    def note(self, line: str):
        """Records the line."""
        self.notes.append(line)

    async def rotate(self):
        """Counts the rotation."""
        self.rotations += 1

    async def close(self):
        """Marks the session closed."""
        self.closed = True


class FakeTools:
    """`ReflectionTools` stand-in recording each `begin`."""

    def __init__(self):
        self.begun: list[tuple[str, str]] = []
        self.passed = []

    def begin(self, conversation_id: str, as_of_turn_id: str):
        """Records the pass and clears the passed thoughts."""
        self.begun.append((conversation_id, as_of_turn_id))
        self.passed = []


class SessionTools(FakeTools):
    """`ReflectionTools` stand-in that also opens a real `ReflectionSession`."""

    names = ["pass_thought"]

    def server(self):
        """Returns a placeholder MCP server."""
        return "server"


class StubPrompt:
    """`ReflectionPrompt` stand-in recording each write."""

    def __init__(self, tmp_path):
        self._tmp_path = tmp_path
        self.calls: list[tuple[str, str | None, list[str]]] = []

    async def write(self, job_id, summary, carried):
        """Records the call and returns a path."""
        self.calls.append((job_id, summary, carried))
        return self._tmp_path / f"{job_id}.md"


async def no_summary(summary, lines, label):
    return None


class Rig:
    """A started loop over fakes and the real log, routing and queue."""

    def __init__(self):
        self.bus = EventBus(asyncio.get_running_loop())
        self.session = FakeSession()
        self.tools = FakeTools()
        self.log = RoomLog()
        self.tasks = FakeTasks()
        self.store = FakeThoughtStore()
        self.queue = ThoughtQueue(self.store, self.bus)
        self.routing = TaskRouting(self.tasks, self.log)
        self.loop = ReflectionLoop(
            self.bus, self.session, self.tools, self.log, self.routing, self.queue
        )
        self.loop.start()

    def exchange(self, *lines: str, turn_id: str = "T-1"):
        """Publishes an `ExchangeRecorded` with `lines`."""
        self.bus.publish(
            ExchangeRecorded(ts=1.0, conversation_id="C-1", turn_id=turn_id, lines=list(lines))
        )

    def turn(self, turn_id: str, speaker: str, interrupted: bool = False, clause: str = ""):
        """Publishes a `TurnRecorded` of the conversation."""
        record = TurnRecord.model_construct(
            turn_id=turn_id,
            conversation_id="C-1",
            speaker=speaker,
            was_interrupted=interrupted,
            interrupted_clause_text=clause or None,
            text="The paper is from 2021. And so on.",
        )
        self.bus.publish(TurnRecorded(ts=1.0, record=record))


@pytest.fixture
async def rig():
    rig = Rig()
    yield rig
    await rig.loop.close()


async def settle():
    await drain()


async def test_an_exchange_starts_a_pass_over_its_lines(rig: Rig):
    rig.exchange("[Person: Denis]: Hello.", "[Said aloud]: Hi.")
    await settle()
    [message] = rig.session.messages
    assert message == "[Tasks]: none queued or running\n[Person: Denis]: Hello.\n[Said aloud]: Hi."
    assert rig.tools.begun == [("C-1", "")]
    assert rig.log.pending() == []


async def test_extra_lines_ride_after_the_tally():
    bus = EventBus(asyncio.get_running_loop())
    session = FakeSession()
    tools = FakeTools()
    log = RoomLog()
    routing = TaskRouting(FakeTasks(), log)

    async def intentions(now: float) -> list[str]:
        return ["[Tasks]: intention I-1 waits for: the grant"]

    loop = ReflectionLoop(
        bus,
        session,
        tools,
        log,
        routing,
        ThoughtQueue(FakeThoughtStore(), bus),
        lines=[intentions],
    )
    loop.start()
    try:
        bus.publish(
            ExchangeRecorded(ts=1.0, conversation_id="C-1", turn_id="T-1", lines=["a"])
        )
        await settle()
    finally:
        await loop.close()
    assert session.messages[0].splitlines() == [
        "[Tasks]: none queued or running",
        "[Tasks]: intention I-1 waits for: the grant",
        "a",
    ]


async def test_the_latest_assistant_turn_is_the_pass_reference(rig: Rig):
    rig.exchange("a")
    await settle()
    rig.turn("T-9", "assistant")
    rig.turn("T-10", "user")
    await settle()
    rig.exchange("b")
    await settle()
    assert rig.tools.begun[-1] == ("C-1", "T-9")


async def test_a_trigger_during_a_pass_starts_one_follow_up_over_the_new_lines(rig: Rig):
    rig.session.gate.clear()
    rig.exchange("a")
    await settle()
    rig.exchange("b")
    rig.exchange("c")
    await settle()
    assert len(rig.session.messages) == 1
    rig.session.gate.set()
    await settle()
    assert [m.splitlines()[-1] for m in rig.session.messages] == ["a", "c"]
    assert rig.session.messages[1].splitlines()[1:] == ["b", "c"]


async def test_a_resolved_thought_writes_its_fate_and_rides_the_next_message(rig: Rig):
    await rig.queue.add(thought("R-1", "second", "It is from 2019."))
    rig.bus.publish(ThoughtResolved(ts=1.0, thought_id="R-1", fate="voiced", turn_id="T-9"))
    await settle()
    assert rig.store.fates == [("R-1", "voiced", "T-9")]
    rig.exchange("a")
    await settle()
    assert rig.session.messages[0].splitlines()[1] == (
        '[Reflection]: your second thought R-1, "It is from 2019.": the quick self said it aloud.'
    )
    rig.exchange("b")
    await settle()
    assert "[Reflection]" not in rig.session.messages[1]


async def test_a_cut_off_answer_rides_the_next_message(rig: Rig):
    rig.turn("T-2", "assistant", interrupted=True, clause="It is from 2021.")
    rig.exchange("a")
    await settle()
    assert rig.session.messages[0].splitlines()[1] == (
        "[Said aloud]: The answer was cut off at: It is from 2021."
    )


async def test_a_task_of_system_two_starts_a_pass_and_enters_the_log(rig: Rig):
    rig.loop.set_conversation("C-1")
    rig.bus.publish(worker_event(started_by="quick"))
    await settle()
    assert rig.session.messages == []
    rig.bus.publish(worker_event())
    await settle()
    [message] = rig.session.messages
    assert "[Task]: K-1 done" in message and "Smith, 2019, in full." in message


async def test_a_task_result_after_the_conversation_ended_starts_no_pass(rig: Rig):
    rig.exchange("a")
    await settle()
    rig.bus.publish(
        ConversationEnded(ts=2.0, conversation_id="C-1", started_ts=0.0, ended_ts=2.0, n_turns=1)
    )
    await settle()
    rig.bus.publish(worker_event())
    await settle()
    assert len(rig.session.messages) == 1


async def test_a_worker_question_starts_a_pass(rig: Rig):
    rig.tasks.records.append(record())
    rig.bus.publish(worker_notice(kind="question", text="Which file?"))
    await settle()
    [message] = rig.session.messages
    assert "[Worker question]: K-1 (Core 1) asks: Which file?" in message
    assert rig.tools.begun == [("C-1", "")]


async def test_restore_opens_the_conversation_for_a_task_result(rig: Rig):
    rig.loop.set_conversation("C-1")
    rig.bus.publish(worker_event())
    await settle()
    assert rig.tools.begun == [("C-1", "")]
    assert "[Task]: K-1 done" in rig.session.messages[0]


async def test_a_lost_pass_leaves_its_lines_pending(rig: Rig):
    rig.session.error = UsagePausedError("spent")
    rig.exchange("a")
    await settle()
    assert rig.log.pending() == ["a"]
    rig.session.error = None
    rig.exchange("b")
    await settle()
    assert rig.session.messages[1].splitlines()[1:] == ["a", "b"]
    assert rig.log.pending() == []


async def test_passed_thoughts_join_the_history(rig: Rig):
    rig.tools.begin = lambda conversation_id, as_of: setattr(
        rig.tools, "passed", [thought("R-2", "second", "It is from 2019.")]
    )
    rig.exchange("a")
    await settle()
    [note] = rig.session.notes
    assert note.startswith("[Reflection]: you passed second thought R-2: It is from 2019.")
    assert "grounds: the wiki page Methods/Smith2019.md" in note


async def test_a_failed_pass_notes_the_thoughts_it_passed_into_the_next_seed(
    base_config, tmp_path
):
    bus = EventBus(asyncio.get_running_loop())
    tools = SessionTools()
    passed = thought("R-2", "second", "It is from 2019.")

    def begin(conversation_id, as_of_turn_id):
        tools.begun.append((conversation_id, as_of_turn_id))
        tools.passed = [passed]

    tools.begin = begin
    prompt = StubPrompt(tmp_path)
    gateway = FakeClaudeGateway()
    gateway.script("reflect", [Fail(ConnectionTroubleError("down"))])
    gateway.script("reflect", [RESULT])
    session = ReflectionSession(
        gateway,
        base_config.reflection,
        tools,
        prompt,
        tmp_path / "wiki",
        no_summary,
        deny=[],
        settings=tmp_path / "read.settings.json",
    )
    log = RoomLog()
    loop = ReflectionLoop(
        bus,
        session,
        tools,
        log,
        TaskRouting(FakeTasks(), log),
        ThoughtQueue(FakeThoughtStore(), bus),
    )
    loop.start()
    try:
        bus.publish(
            ExchangeRecorded(ts=1.0, conversation_id="C-1", turn_id="T-1", lines=["a"])
        )
        await settle()
        [note] = [line for line in session.snapshot().lines if "you passed" in line]
        bus.publish(
            ExchangeRecorded(ts=2.0, conversation_id="C-1", turn_id="T-2", lines=["b"])
        )
        await settle()
    finally:
        await loop.close()
    assert note.startswith("[Reflection]: you passed second thought R-2")
    assert note in prompt.calls[1][2]


async def test_closing_the_loop_cancels_a_pass_a_queued_exchange_started(rig: Rig):
    rig.session.gate.clear()
    rig.exchange("a")
    await rig.loop.close()
    await settle()
    assert rig.loop._pass is None
    assert rig.session.closed


async def test_the_end_of_a_conversation_cancels_the_pass_and_rotates(rig: Rig):
    await rig.queue.add(thought("R-1", "background"))
    rig.session.gate.clear()
    rig.exchange("a")
    await settle()
    rig.bus.publish(
        ConversationEnded(ts=2.0, conversation_id="C-1", started_ts=0.0, ended_ts=2.0, n_turns=1)
    )
    await settle()
    assert rig.session.cancelled == 1 and rig.session.rotations == 1
    assert rig.store.fates == [("R-1", "expired", None)]
    assert rig.log.pending() == []


async def test_a_usage_pause_cancels_the_pass(rig: Rig):
    rig.session.gate.clear()
    rig.exchange("a")
    await settle()
    status = SystemStatus(system="claude", status="usage_paused", detail=None, took_s=None)
    rig.bus.publish(SystemStatusChanged(ts=2.0, status=status))
    await settle()
    assert rig.session.cancelled == 1
    assert rig.log.pending() == ["a"]
