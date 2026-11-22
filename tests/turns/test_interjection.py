import asyncio
from pathlib import Path

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import Injection, ProposalResolved, TypedMode, WorkerNotice
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.interjection import Interjection
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.riders import Riders
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import (
    FakeConversationStore,
    FakeProposalStore,
    FakeResponder,
    FakeSpeechOutput,
    FakeTurnLog,
    FakeVoice,
    RecordingBus,
    VirtualClock,
    proposal,
)

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")


class Rig:
    """An interjection wired to fakes on a virtual clock."""

    def __init__(self):
        self.time = VirtualClock()
        self.bus = RecordingBus()
        self.log = FakeTurnLog()
        self.speech_out = FakeSpeechOutput(self.time)
        self.typed = TypedMode()
        self.responder = FakeResponder(self.time, "unused")
        self.responder.inject_reply = "Told."
        self.resolved: list[tuple[str, str | None, str | None]] = []
        self.presented: list[tuple[str, str, float]] = []
        self.unpresented: list[str] = []
        self.machine = TurnStateMachine(self.bus, self.time.now(), lambda: None)
        self.runner = ReplyRunner(
            self.machine, self.speech_out, self.responder, self.time.now
        )
        self.conversations = FakeConversationStore()
        clock = ConversationClock(
            CONFIG.turns, self.bus, self.conversations, self.log, self.time.now
        )
        self.recorder = TurnRecorder(self.log, self.bus, clock, "voice", self.time.now)
        self.queue = ProposalQueue(
            CONFIG.heartbeat,
            self.bus,
            FakeProposalStore(),
            self.machine,
            None,
            lambda now: False,
            Riders(),
        )
        self.interjection = Interjection(
            self.runner,
            self.recorder,
            self.queue,
            self.speech_out,
            self.typed,
            self.responder,
            lambda thought_id, fate, turn_id: self.resolved.append(
                (thought_id, fate, turn_id)
            ),
            self.time.now,
            self.time.sleep,
            presented=lambda question_id, turn_id, ts: self.presented.append(
                (question_id, turn_id, ts)
            ),
            unpresented=self.unpresented.append,
        )

    async def deliver(self, source: str):
        """Delivers a proposal from `source` and lets it play out."""
        self.machine.enter("interjecting", self.time.now())
        self.runner.start(
            self.interjection.deliver(proposal(source, 1, self.time.now()), self.time.now())
        )
        await self.time.advance(1.0)


async def test_a_worker_injection_is_told_and_carries_the_task_id():
    rig = Rig()
    await rig.deliver("worker")
    assert [i.lines for i in rig.responder.injected] == [["[Task]: Done"]]
    assert rig.speech_out.said == [("answer", "Told.")]
    (turn,) = rig.log.records
    assert (turn.end_of_turn_mode, turn.task_id, turn.injected_ids) == (
        "proactive",
        "K-1",
        ["M-1"],
    )
    assert [e.outcome for e in rig.bus.of(ProposalResolved)] == ["delivered"]
    assert rig.responder.conversations == [turn.conversation_id]
    assert rig.machine.state == "idle"


async def test_a_second_round_turn_records_the_plain_task_id():
    rig = Rig()
    second = proposal("worker", 1, rig.time.now()).model_copy(
        update={
            "source_ref": "K-1#2",
            "injection": Injection(kind="task", lines=["[Task]: Done"], source_ref="K-1"),
        }
    )
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.deliver(second, rig.time.now()))
    await rig.time.advance(1.0)
    (turn,) = rig.log.records
    assert turn.task_id == "K-1"


async def test_a_question_delivery_records_the_task_id():
    rig = Rig()
    question = rig.queue.from_question(
        WorkerNotice(
            ts=rig.time.now(),
            task_id="K-1",
            core="Core 1",
            kind="question",
            text="Which file?",
            question_id="Q-7",
        ),
        rig.time.now(),
    )
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.deliver(question, rig.time.now()))
    await rig.time.advance(1.0)
    (turn,) = rig.log.records
    assert (turn.end_of_turn_mode, turn.task_id) == ("proactive", "K-1")


async def test_a_question_delivery_presents_its_question_with_the_turn_that_spoke_it():
    rig = Rig()
    now = rig.time.now()
    question = proposal("question", 1, now)
    rig.machine.enter("interjecting", now)
    rig.runner.start(rig.interjection.deliver(question, now))
    await rig.time.advance(1.0)
    (turn,) = rig.log.records
    assert rig.presented == [(question.source_ref, turn.turn_id, turn.t_start)]
    assert rig.unpresented == []


async def test_a_silent_question_delivery_reports_its_question_unheard():
    rig = Rig()
    rig.responder.voice = FakeVoice("")
    rig.responder.inject_reply = "<|nothing|>"
    now = rig.time.now()
    question = proposal("question", 1, now)
    rig.machine.enter("interjecting", now)
    rig.runner.start(rig.interjection.deliver(question, now))
    await rig.time.advance(1.0)
    assert rig.log.records == []
    assert rig.presented == []
    assert rig.unpresented == [question.source_ref]


async def test_a_cut_question_delivery_presents_its_question():
    rig = Rig()
    rig.responder.inject_reply = "Told you so."
    now = rig.time.now()
    question = proposal("question", 1, now)
    rig.machine.enter("interjecting", now)
    rig.runner.start(rig.interjection.deliver(question, now))
    await rig.time.advance(0.05)
    await rig.runner.cut()
    await rig.time.advance(1.0)
    (turn,) = rig.log.records
    assert turn.was_interrupted
    assert rig.presented == [(question.source_ref, turn.turn_id, turn.t_start)]
    assert rig.unpresented == []


async def test_a_failed_question_delivery_reports_its_question_unheard():
    rig = Rig()
    rig.responder.error = RuntimeError("down")
    now = rig.time.now()
    question = proposal("question", 1, now)
    rig.machine.enter("interjecting", now)
    rig.runner.start(rig.interjection.deliver(question, now))
    await rig.time.advance(1.0)
    assert rig.presented == []
    assert rig.unpresented == [question.source_ref]


async def test_a_worker_result_delivery_presents_nothing():
    rig = Rig()
    now = rig.time.now()
    rig.machine.enter("interjecting", now)
    rig.runner.start(rig.interjection.deliver(proposal("worker", 1, now), now))
    await rig.time.advance(1.0)
    assert rig.presented == []
    assert rig.unpresented == []


async def test_a_task_result_after_a_typed_turn_is_recorded_as_text():
    rig = Rig()
    rig.typed.on = True
    await rig.deliver("worker")
    (turn,) = rig.log.records
    assert turn.channel == "text"


async def test_a_nothing_answer_writes_no_turn_and_the_proposal_is_delivered():
    rig = Rig()
    rig.responder.inject_reply = ""
    await rig.deliver("worker")
    assert rig.speech_out.said == []
    assert rig.log.records == []
    assert [e.outcome for e in rig.bus.of(ProposalResolved)] == ["delivered"]
    assert rig.machine.state == "idle"


async def test_a_failing_delivery_is_logged_and_returns_to_idle():
    rig = Rig()

    async def broken(clauses, utterance_id):
        raise RuntimeError("mind failed")

    rig.speech_out.say = broken
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await rig.deliver("heartbeat")
    logger.remove(sink)
    assert any("mind failed" in error for error in errors)
    assert rig.machine.state == "idle"


async def test_a_heartbeat_injection_is_told_without_a_task_id():
    rig = Rig()
    await rig.deliver("heartbeat")
    assert rig.speech_out.said == [("answer", "Told.")]
    assert rig.log.records[0].task_id is None


async def test_a_repair_is_written_in_repair_mode_and_reports_the_thought():
    rig = Rig()
    injection = Injection(
        kind="second_thought", lines=["[Second thought]: It is 2019."], source_ref="R-1"
    )
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.repair("R-1", injection, rig.time.now()))
    await rig.time.advance(1.0)
    assert rig.responder.injected == [injection]
    (turn,) = rig.log.records
    assert (turn.end_of_turn_mode, turn.task_id) == ("repair", None)
    assert rig.resolved == [("R-1", "voiced", turn.turn_id)]
    assert rig.bus.of(ProposalResolved) == []


async def test_a_declined_repair_writes_no_turn():
    rig = Rig()
    rig.responder.inject_reply = ""
    injection = Injection(kind="second_thought", lines=["[Second thought]: x"], source_ref="R-1")
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.repair("R-1", injection, rig.time.now()))
    await rig.time.advance(1.0)
    assert rig.log.records == []
    assert rig.resolved == [("R-1", "declined", None)]
    (opened, _), = rig.conversations.opened
    assert rig.responder.conversations == [opened]


async def test_a_repair_whose_turn_write_raises_still_reports_its_fate():
    rig = Rig()

    async def broken(*args, **kwargs):
        raise RuntimeError("turn log broke")

    rig.recorder.reply = broken
    injection = Injection(kind="second_thought", lines=["[Second thought]: x"], source_ref="R-1")
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.repair("R-1", injection, rig.time.now()))
    await rig.time.advance(1.0)
    assert rig.resolved == [("R-1", "voiced", None)]


async def test_a_repair_resolves_its_steered_thoughts_before_its_own():
    rig = Rig()
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["It was 2020."]
    injection = Injection(kind="second_thought", lines=["[Second thought]: x"], source_ref="R-1")
    steer = Injection(kind="second_thought", lines=["[Second thought]: y"], source_ref="R-2")
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.repair("R-1", injection, rig.time.now()))
    await rig.time.advance(0.05)
    assert await rig.runner.steer(steer) is True
    await rig.time.advance(1.0)
    assert rig.speech_out.said == [("answer", "Told."), ("answer", "It was 2020.")]
    (turn,) = rig.log.records
    assert rig.resolved == [("R-2", "voiced", turn.turn_id), ("R-1", "voiced", turn.turn_id)]


async def test_a_barge_in_after_the_repair_query_reached_the_session_absorbs_the_thought():
    rig = Rig()
    rig.responder.delay_s = 0.5
    injection = Injection(kind="second_thought", lines=["[Second thought]: x"], source_ref="R-1")
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.repair("R-1", injection, rig.time.now()))
    await rig.time.advance(0.1)
    await rig.runner.cut()
    await rig.time.advance(1.0)
    assert rig.log.records == []
    assert rig.resolved == [("R-1", "absorbed", None)]


async def test_a_question_delivery_cancelled_before_it_starts_reports_its_question_unheard():
    rig = Rig()
    now = rig.time.now()
    question = proposal("question", 1, now)
    rig.machine.enter("interjecting", now)
    task = rig.runner.start(rig.interjection.deliver(question, now))
    task.add_done_callback(lambda _: rig.interjection.closed(question))
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)
    assert rig.unpresented == [question.source_ref]


async def test_a_question_delivery_that_ran_reports_once():
    rig = Rig()
    now = rig.time.now()
    question = proposal("question", 1, now)
    rig.machine.enter("interjecting", now)
    task = rig.runner.start(rig.interjection.deliver(question, now))
    task.add_done_callback(lambda _: rig.interjection.closed(question))
    await rig.time.advance(1.0)
    (turn,) = rig.log.records
    assert rig.presented == [(question.source_ref, turn.turn_id, turn.t_start)]
    assert rig.unpresented == []


async def test_a_worker_delivery_cancelled_before_it_starts_reports_nothing():
    rig = Rig()
    now = rig.time.now()
    worker = proposal("worker", 1, now)
    rig.machine.enter("interjecting", now)
    task = rig.runner.start(rig.interjection.deliver(worker, now))
    task.add_done_callback(lambda _: rig.interjection.closed(worker))
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)
    assert rig.unpresented == []
