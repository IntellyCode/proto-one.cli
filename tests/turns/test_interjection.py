from pathlib import Path

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import TypedMode
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.interjection import RETRY_S, Interjection
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import (
    FakeConversationStore,
    FakeResponder,
    FakeSpeechOutput,
    FakeTurnLog,
    RecordingBus,
    VirtualClock,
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
        self.machine = TurnStateMachine(self.bus)
        self.runner = ReplyRunner(self.machine, self.speech_out, self.responder, self.time.now)
        clock = ConversationClock(self.bus, FakeConversationStore(), self.log, self.time.now)
        self.recorder = TurnRecorder(self.log, self.bus, clock, "voice", self.time.now)
        self.interjection = Interjection(
            self.runner,
            self.recorder,
            self.speech_out,
            self.typed,
            self.responder,
            self.time.now,
        )

    async def deliver(self, source: str = "interjection"):
        """Runs one turn of Jarvis's own, written as `source`, and lets it play out."""
        self.machine.enter("interjecting", self.time.now())
        self.runner.start(self.interjection.deliver(source, self.time.now()))
        await self.time.advance(1.0)


async def test_the_turn_jarvis_starts_is_written_as_proactive_and_reported_heard():
    rig = Rig()
    await rig.deliver()
    assert rig.speech_out.said == ["Told."]
    (turn,) = rig.log.records
    assert (turn.end_of_turn_mode, turn.task_id, turn.channel) == ("proactive", None, "voice")
    assert rig.responder.heard == 1
    assert rig.responder.conversations == [turn.conversation_id]
    assert rig.machine.state == "idle"


async def test_the_turn_is_written_with_the_source_it_is_given():
    rig = Rig()
    await rig.deliver("agent_report")
    (turn,) = rig.log.records
    assert turn.source == "agent_report"


async def test_a_delivery_after_a_typed_turn_is_recorded_as_text():
    rig = Rig()
    rig.typed.on = True
    await rig.deliver()
    (turn,) = rig.log.records
    assert turn.channel == "text"


async def test_a_nothing_answer_writes_no_turn_and_is_reported_heard():
    rig = Rig()
    rig.responder.inject_reply = ""
    await rig.deliver()
    assert rig.speech_out.said == []
    assert rig.log.records == []
    assert rig.responder.heard == 1
    assert rig.machine.state == "idle"


async def test_a_failing_delivery_is_logged_and_postpones_the_next():
    rig = Rig()

    async def broken(clauses, utterance_id):
        raise RuntimeError("mind failed")

    rig.speech_out.say = broken
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await rig.deliver()
    logger.remove(sink)
    assert any("mind failed" in error for error in errors)
    assert rig.machine.state == "idle"
    assert rig.responder.heard == 0
    assert not rig.interjection.due(rig.time.now())
    assert rig.interjection.due(rig.time.now() + RETRY_S)


async def test_a_failed_query_postpones_the_next_until_one_completes():
    rig = Rig()
    rig.responder.failing = True
    await rig.deliver()
    assert rig.responder.heard == 0
    assert not rig.interjection.due(rig.time.now())
    rig.responder.failing = False
    assert rig.interjection.due(rig.time.now())


async def test_the_lines_an_interjection_played_in_full_reach_the_responder():
    rig = Rig()
    rig.responder.speech_id = "S1"
    await rig.deliver()
    assert rig.responder.lines == ["S1"]
