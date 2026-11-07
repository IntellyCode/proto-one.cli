from pathlib import Path

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import ProposalResolved
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.interjection import Interjection
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.reply_runner import ReplyRunner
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
        self.responder = FakeResponder(self.time, "unused")
        self.machine = TurnStateMachine(self.bus, self.time.now(), lambda: None)
        self.runner = ReplyRunner(
            self.machine, self.speech_out, self.responder, None, self.time.now
        )
        clock = ConversationClock(
            CONFIG.turns, self.bus, FakeConversationStore(), self.log, self.time.now
        )
        recorder = TurnRecorder(self.log, self.bus, clock, "voice", self.time.now)
        self.queue = ProposalQueue(
            CONFIG.heartbeat, self.bus, FakeProposalStore(), self.machine, None, lambda now: False
        )
        self.interjection = Interjection(
            self.runner, recorder, self.queue, self.speech_out, self.responder, self.time.now
        )

    async def deliver(self, source: str):
        """Delivers a proposal from `source` and lets it play out."""
        self.machine.enter("interjecting", self.time.now())
        self.runner.start(
            self.interjection.deliver(proposal(source, 1, self.time.now()), self.time.now())
        )
        await self.time.advance(1.0)


async def test_worker_text_is_spoken_verbatim_and_carries_the_task_id():
    rig = Rig()
    await rig.deliver("worker")
    assert rig.speech_out.said == [("answer", "The answer is ready.")]
    (turn,) = rig.log.records
    assert (turn.end_of_turn_mode, turn.task_id, turn.injected_ids) == ("proactive", "K-1", [])
    assert [e.outcome for e in rig.bus.of(ProposalResolved)] == ["delivered"]
    assert rig.machine.state == "idle"


async def test_a_failing_delivery_is_logged_and_returns_to_idle():
    rig = Rig()

    async def broken(chunks, lane, utterance_id):
        raise RuntimeError("mind failed")

    rig.speech_out.say = broken
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await rig.deliver("heartbeat")
    logger.remove(sink)
    assert any("mind failed" in error for error in errors)
    assert rig.machine.state == "idle"


async def test_an_instruction_is_phrased_by_the_responder():
    rig = Rig()
    await rig.deliver("heartbeat")
    assert rig.speech_out.said == [("answer", "Phrased: Mention the new page.")]
    assert rig.log.records[0].task_id is None
