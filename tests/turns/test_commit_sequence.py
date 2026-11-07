from pathlib import Path

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import FinalTranscript, TurnStateChanged
from jarvis.turns.bridge_feed import BridgeFeed
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import (
    FakeBridge,
    FakeConversationStore,
    FakePauseLog,
    FakeResponder,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeTurnLog,
    RecordingBus,
    VirtualClock,
    tokens,
    words,
)

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = CONFIG.turns
REPLY = "One two three."
BRIDGE = "Right, the plan."
HEARD = "what is the plan"


class Rig:
    """A commit sequence wired to fakes on a virtual clock."""

    def __init__(self, bridged: bool = True):
        self.time = VirtualClock()
        self.bus = RecordingBus()
        self.log = FakeTurnLog()
        self.speech_in = FakeSpeechInput()
        self.speech_out = FakeSpeechOutput(self.time)
        self.responder = FakeResponder(self.time, REPLY)
        self.machine = TurnStateMachine(self.bus, self.time.now(), lambda: None)
        self.bridge = FakeBridge()
        self.runner = ReplyRunner(
            self.machine, self.speech_out, self.responder, self.bridge, self.time.now
        )
        clock = ConversationClock(
            TURNS, self.bus, FakeConversationStore(), self.log, self.time.now, self.time.sleep
        )
        recorder = TurnRecorder(self.log, self.bus, clock, "voice", self.time.now)
        self.pauses = FakePauseLog()
        self.pause = PauseRecorder(
            TURNS, self.speech_in, self.pauses, clock, None, TURNS.eot.resume_window_ms
        )
        feed = BridgeFeed(CONFIG.bridge, self.bridge, None, recorder) if bridged else None
        self.sequence = CommitSequence(
            self.machine,
            self.runner,
            recorder,
            self.pause,
            feed,
            self.speech_in,
            self.speech_out,
            self.responder,
            self.time.now,
        )

    def final(self, text: str) -> float:
        """Sets the final transcript of `text` ending now; returns its end."""
        end = self.time.now()
        self.speech_in.final = FinalTranscript(
            ts=end,
            utterance_id="U-1",
            text=text,
            raw_text=text,
            words=words(text, end),
            tokens=tokens(text, end),
            corrections=[],
            t_start=end - 1,
            t_end=end,
            mean_confidence=None,
        )
        return end

    async def committed(self) -> float:
        """Commits `HEARD` 0.6 s after its last word; returns the last word's end."""
        end = self.final(HEARD)
        self.pause.open(end)
        self.machine.enter("user_paused", end)
        await self.time.advance(0.6)
        await self.sequence.commit("confident", self.time.now(), HEARD)
        return end


async def test_commit_plays_the_line_at_once_and_records_it_as_filler():
    rig = Rig()
    rig.bridge.ready = BRIDGE
    end = await rig.committed()
    assert rig.machine.state == "bridge_speaking"
    await rig.time.advance(0.01)
    assert rig.bridge.takes == [HEARD]
    assert rig.speech_out.said[0] == ("bridge", BRIDGE)
    assert rig.responder.prepared == [(rig.log.records[0].conversation_id, HEARD)]
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert rig.responder.calls == [(user, BRIDGE)]
    assert assistant.text == REPLY
    assert (assistant.bridge_source, assistant.bridge_text) == ("haiku_speculative", BRIDGE)
    assert assistant.latency_to_first_audio_ms == pytest.approx(600, abs=1)
    assert end < assistant.t_start
    assert assistant.injected_ids == ["M-1"]
    assert [e.new for e in rig.bus.of(TurnStateChanged)][-3:] == [
        "bridge_speaking",
        "answer_speaking",
        "idle",
    ]
    await rig.pause.watch(rig.time.now(), False)
    (pause,) = rig.pauses.records
    assert (pause.verdict, pause.outcome, pause.turn_id) == ("commit", "committed", user.turn_id)


async def test_a_social_line_is_the_whole_reply():
    rig = Rig()
    rig.bridge.ready = rig.bridge.social = "Hello, Denis."
    rig.responder.reply = ""
    await rig.committed()
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert rig.responder.calls == [(user, "Hello, Denis.")]
    assert (assistant.text, assistant.bridge_text) == ("Hello, Denis.", None)


async def test_without_a_line_the_answer_comes_alone():
    rig = Rig()
    await rig.committed()
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert rig.responder.calls == [(user, None)]
    assert (assistant.bridge_source, assistant.text) == ("none", REPLY)
    assert ("bridge", BRIDGE) not in rig.speech_out.said


async def test_commit_without_a_bridge_enters_answer_speaking():
    rig = Rig(bridged=False)
    await rig.committed()
    assert rig.machine.state == "answer_speaking"


async def test_voice_reply_cut_before_the_answer_writes_only_the_user_turn():
    rig = Rig()
    rig.final(HEARD)
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.voice("T-1", "confident", HEARD, rig.time.now()))
    await rig.runner.cut()
    await rig.time.advance(1.0)
    (user,) = rig.log.records
    assert user.speaker == "user"
    assert rig.responder.calls == []


async def test_a_typed_turn_writes_its_line_then_the_answer():
    rig = Rig()
    rig.bridge.ready = BRIDGE
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.text("what is the plan", rig.time.now()))
    await rig.time.advance(1.0)
    user, assistant = rig.log.records
    assert (user.channel, user.end_of_turn_mode) == ("text", "text")
    assert rig.bridge.takes == ["what is the plan"]
    assert rig.responder.calls == [(user, BRIDGE)]
    assert sorted(rig.speech_out.said) == [("answer", REPLY), ("bridge", BRIDGE)]
    assert (assistant.text, assistant.bridge_text) == (REPLY, BRIDGE)
    assert rig.machine.state == "idle"


async def test_a_reply_that_raises_before_speaking_says_it_lost_its_thread_and_finishes():
    rig = Rig()
    rig.bridge.ready = BRIDGE
    rig.bridge.lost_line = "Sorry, I lost my thread there."
    rig.responder.reply = ""
    rig.responder.error = RuntimeError("mind stream broke")
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await rig.committed()
    await rig.time.advance(2.0)
    logger.remove(sink)
    _, assistant = rig.log.records
    assert ("bridge", "Sorry, I lost my thread there.") in rig.speech_out.said
    assert (assistant.text, assistant.bridge_text, assistant.was_interrupted) == ("", BRIDGE, True)
    assert any("mind stream broke" in error for error in errors)
    assert rig.machine.state == "idle"


async def test_a_reply_that_raises_after_speaking_keeps_what_was_said():
    rig = Rig()
    rig.bridge.lost_line = "Sorry, I lost my thread there."
    rig.responder.error = RuntimeError("mind stream broke")
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert (assistant.text, assistant.was_interrupted) == (REPLY, True)
    assert rig.machine.state == "idle"


async def test_a_failed_reply_without_a_lost_line_records_the_failure_and_keeps_the_filler():
    rig = Rig()
    rig.bridge.ready = BRIDGE
    rig.responder.reply = ""
    rig.responder.error = RuntimeError("error result")
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert (assistant.text, assistant.bridge_text, assistant.was_interrupted) == ("", BRIDGE, True)
    assert rig.machine.state == "idle"


async def test_a_failing_flush_still_returns_the_controller_to_idle():
    rig = Rig()

    async def broken():
        raise RuntimeError("stt died")

    rig.speech_in.flush = broken
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await rig.committed()
    await rig.time.advance(1.0)
    logger.remove(sink)
    assert rig.machine.state == "idle"
    assert any("Voice reply" in error for error in errors)
