from pathlib import Path

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import Injection, ProposalResolved, TypedMode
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
        self.machine = TurnStateMachine(self.bus, self.time.now(), lambda: None)
        self.runner = ReplyRunner(self.machine, self.speech_out, self.responder, self.time.now)
        clock = ConversationClock(self.bus, FakeConversationStore(), self.log, self.time.now)
        self.recorder = TurnRecorder(self.log, self.bus, clock, "voice", self.time.now)
        self.queue = ProposalQueue(self.bus, FakeProposalStore(), self.machine, Riders())
        self.interjection = Interjection(
            self.runner,
            self.recorder,
            self.queue,
            self.speech_out,
            self.typed,
            self.responder,
            self.time.now,
        )

    async def deliver(self, source: str = "session"):
        """Delivers a proposal from `source` and lets it play out."""
        self.machine.enter("interjecting", self.time.now())
        self.runner.start(
            self.interjection.deliver(proposal(source, 1, self.time.now()), self.time.now())
        )
        await self.time.advance(1.0)


async def test_a_session_injection_is_told_and_written_as_a_proactive_turn():
    rig = Rig()
    await rig.deliver()
    assert [i.lines for i in rig.responder.injected] == [
        ["[Session build]: finished all its work."]
    ]
    assert rig.speech_out.said == [("answer", "Told.")]
    (turn,) = rig.log.records
    assert (turn.end_of_turn_mode, turn.task_id, turn.channel) == ("proactive", None, "voice")
    assert [e.outcome for e in rig.bus.of(ProposalResolved)] == ["delivered"]
    assert rig.responder.conversations == [turn.conversation_id]
    assert rig.machine.state == "idle"


async def test_an_agent_report_is_written_with_the_agent_report_source():
    rig = Rig()
    await rig.deliver(source="agent")
    (turn,) = rig.log.records
    assert turn.source == "agent_report"


async def test_a_session_injection_is_written_with_the_interjection_source():
    rig = Rig()
    await rig.deliver(source="session")
    (turn,) = rig.log.records
    assert turn.source == "interjection"


async def test_a_delivery_after_a_typed_turn_is_recorded_as_text():
    rig = Rig()
    rig.typed.on = True
    await rig.deliver()
    (turn,) = rig.log.records
    assert turn.channel == "text"


async def test_a_nothing_answer_writes_no_turn_and_the_proposal_is_delivered():
    rig = Rig()
    rig.responder.inject_reply = ""
    await rig.deliver()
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
    await rig.deliver("status")
    logger.remove(sink)
    assert any("mind failed" in error for error in errors)
    assert rig.machine.state == "idle"


async def test_a_retell_speaks_and_writes_its_turn_outside_the_queue():
    rig = Rig()
    injection = Injection(kind="status", lines=["[Status]: caught up"], source_ref="C-1")
    rig.machine.enter("interjecting", rig.time.now())
    rig.runner.start(rig.interjection.retell(injection, rig.time.now()))
    await rig.time.advance(1.0)
    assert rig.speech_out.said == [("answer", "Told.")]
    assert len(rig.log.records) == 1
    assert rig.bus.of(ProposalResolved) == []


async def test_the_lines_an_interjection_played_in_full_reach_the_responder():
    rig = Rig()
    rig.responder.speech_id = "S1"
    await rig.deliver()
    assert rig.responder.lines == ["S1"]
