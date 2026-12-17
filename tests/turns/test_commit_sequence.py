import math
from collections.abc import Callable
from pathlib import Path

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import (
    FinalTranscript,
    TurnStateChanged,
    TypedMode,
)
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.queued_speech import QueuedSpeech
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.fakes.owner import owner
from tests.turns.fakes import (
    FakeConversationStore,
    FakeResponder,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeTurnLog,
    FakeVoice,
    RecordingBus,
    VirtualClock,
    tokens,
    words,
)

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = CONFIG.turns
REPLY = "One two three."
HEARD = "what is the plan"


class Rig:
    """A commit sequence wired to fakes on a virtual clock."""

    def __init__(
        self,
        voice: FakeVoice | None = None,
        speech: Callable[[VirtualClock], FakeSpeechOutput] | None = None,
        responder: Callable[[VirtualClock], FakeResponder] | None = None,
    ):
        self.time = VirtualClock()
        self.bus = RecordingBus()
        self.log = FakeTurnLog()
        self.speech_in = FakeSpeechInput()
        self.speech_out = speech(self.time) if speech is not None else FakeSpeechOutput(self.time)
        self.responder = (
            responder(self.time) if responder is not None else FakeResponder(self.time, REPLY)
        )
        self.typed = TypedMode()
        if voice is not None:
            self.responder.voice = voice
        self.machine = TurnStateMachine(self.bus, self.time.now(), lambda: None)
        self.runner = ReplyRunner(self.machine, self.speech_out, self.responder, self.time.now)
        clock = ConversationClock(self.bus, FakeConversationStore(), self.log, self.time.now)
        recorder = self.recorder = TurnRecorder(self.log, self.bus, clock, "voice", self.time.now)
        self.pause = PauseRecorder(clock)
        self.runs = SpeakerRuns(owner())
        self.held = QueuedSpeech()
        self.sequence = CommitSequence(
            self.machine,
            self.runner,
            recorder,
            self.pause,
            self.speech_in,
            self.runs,
            self.speech_out,
            self.typed,
            self.responder,
            self.held,
            self.time.now,
            self.time.sleep,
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

    def empty_final(self) -> float:
        """Sets an empty final transcript ending now; returns its end."""
        end = self.time.now()
        self.speech_in.final = FinalTranscript(
            ts=end,
            utterance_id="U-1",
            text="",
            raw_text="",
            words=[],
            tokens=[],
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
        await self.sequence.commit(
            "confident", self.time.now(), None, self.speech_in.final, -math.inf
        )
        return end


async def test_commit_enters_answer_speaking_and_records_the_spoken_answer(closed_pauses):
    rig = Rig()
    end = await rig.committed()
    assert rig.machine.state == "answer_speaking"
    await rig.time.advance(2.5)
    user, assistant = rig.log.records
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == [("answer", REPLY)]
    assert assistant.text == REPLY
    assert (assistant.bridge_source, assistant.bridge_text) == ("none", None)
    assert assistant.latency_to_first_audio_ms == pytest.approx(600, abs=1)
    assert end < assistant.t_start
    assert assistant.injected_ids == []
    assert [e.new for e in rig.bus.of(TurnStateChanged)][-2:] == [
        "answer_speaking",
        "idle",
    ]
    await rig.pause.watch(rig.time.now(), False)
    (pause,) = closed_pauses.lines
    assert (pause["verdict"], pause["outcome"], pause["turn"]) == (
        "commit",
        "committed",
        user.turn_id,
    )


async def test_the_voice_words_the_answer_and_records_its_clauses():
    worded = "The plan is settled."
    rig = Rig(voice=FakeVoice(worded))
    await rig.committed()
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == [("answer", worded)]
    assert assistant.text == worded
    assert [e.new for e in rig.bus.of(TurnStateChanged)][-2:] == [
        "answer_speaking",
        "idle",
    ]


async def test_the_assistant_turn_keeps_the_mind_text_and_the_spoken_text():
    worded = "The plan is settled."
    rig = Rig(voice=FakeVoice(worded))
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert assistant.text == worded
    assert assistant.raw_text == REPLY


async def test_a_mind_error_leaves_the_turn_silent_and_at_idle():
    rig = Rig()
    rig.responder.reply = ""
    rig.responder.error = RuntimeError("mind stream broke")
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await rig.committed()
    await rig.time.advance(2.0)
    logger.remove(sink)
    (_, assistant) = rig.log.records
    assert rig.speech_out.said == []
    assert (assistant.text, assistant.was_interrupted) == ("", True)
    assert rig.machine.state == "idle"
    assert any("mind stream broke" in error for error in errors)


async def test_voice_reply_cut_before_the_answer_writes_only_the_user_turn():
    rig = Rig()
    rig.final(HEARD)
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.voice("T-1", "confident", rig.speech_in.final, rig.time.now()))
    await rig.runner.stop()
    await rig.time.advance(1.0)
    (user,) = rig.log.records
    assert user.speaker == "user"
    assert rig.speech_out.said == []


async def test_a_resume_cut_before_the_answer_writes_only_the_user_turn():
    rig = Rig()
    rig.final(HEARD)
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.voice("T-1", "confident", rig.speech_in.final, rig.time.now()))
    await rig.runner.stop()
    await rig.time.advance(1.0)
    (user,) = rig.log.records
    assert user.speaker == "user"


async def test_a_typed_turn_writes_its_line_then_the_answer():
    rig = Rig()
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.text("what is the plan", rig.time.now()))
    await rig.time.advance(1.0)
    user, assistant = rig.log.records
    assert (user.channel, user.end_of_turn_mode) == ("text", "text")
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == [("answer", REPLY)]
    assert assistant.text == REPLY
    assert rig.machine.state == "idle"


async def test_a_voice_commit_hands_the_speech_end_to_the_mind():
    rig = Rig()
    end = rig.final(HEARD)
    rig.pause.open(end)
    rig.machine.enter("user_paused", end)
    await rig.time.advance(0.6)
    await rig.sequence.commit("confident", rig.time.now(), end, rig.speech_in.final, -math.inf)
    await rig.time.advance(2.0)
    assert rig.responder.speech_ends == [end]


async def test_a_spoken_reply_records_its_assistant_turn_as_voice():
    rig = Rig()
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert assistant.channel == "voice"


async def test_a_reply_that_raises_after_speaking_keeps_what_was_said():
    rig = Rig()
    rig.responder.error = RuntimeError("mind stream broke")
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert (assistant.text, assistant.was_interrupted) == (REPLY, True)
    assert rig.machine.state == "idle"


async def test_a_spent_turn_speaks_the_gate_line():
    rig = Rig()
    line = "You've hit the Claude usage limit, Alex. I'll start again after 3:15am."
    rig.responder.reply = ""
    rig.responder.error = UsagePausedError(line)
    await rig.committed()
    await rig.time.advance(2.0)
    assert ("answer", line) in rig.speech_out.said
    assert rig.machine.state == "idle"


async def test_a_failed_reply_records_the_failure():
    rig = Rig()
    rig.responder.reply = ""
    rig.responder.error = RuntimeError("error result")
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert (assistant.text, assistant.was_interrupted) == ("", True)
    assert rig.machine.state == "idle"


async def test_a_mind_that_loses_its_connection_speaks_the_connection_line():
    rig = Rig()
    rig.responder.reply = ""
    rig.responder.error = ConnectionTroubleError("connection dropped")
    await rig.committed()
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert user.speaker == "user"
    assert ("answer", "The connection dropped.") in rig.speech_out.said
    assert (assistant.text, assistant.was_interrupted) == (
        "The connection dropped.",
        True,
    )
    assert rig.machine.state == "idle"


async def test_a_failed_write_returns_the_held_items_to_the_hold():
    rig = Rig()
    rig.held.hold_text("and the weather")

    async def broken(record):
        raise RuntimeError("disk full")

    rig.log.append = broken
    with pytest.raises(RuntimeError):
        await rig.sequence.write_held(rig.time.now())
    assert rig.held.take() == ["and the weather"]


def held_final(text: str, end: float) -> FinalTranscript:
    """Returns the final transcript of `text`, said for 2 s up to `end`."""
    return FinalTranscript(
        ts=end,
        utterance_id="U-H",
        text=text,
        raw_text=text,
        words=words(text, end),
        tokens=tokens(text, end),
        corrections=[],
        t_start=end - 2.0,
        t_end=end,
        mean_confidence=None,
    )


async def test_a_voice_commit_leaves_held_items_for_the_idle_reply():
    rig = Rig()
    now = rig.time.now()
    final = held_final("can I see it too", now)
    rig.held.hold_voice(final, rig.runs.heard(final))
    await rig.time.advance(1.0)
    await rig.committed()
    await rig.time.advance(2.0)
    request, assistant = rig.log.records
    assert rig.responder.calls == [request]
    assert rig.held.pending
    assert assistant.speaker == "assistant"
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.queued(rig.time.now()))
    await rig.time.advance(2.0)
    held = next(record for record in rig.log.records if record.text == "can I see it too")
    assert held.person_id == "owner"
    assert not rig.held.pending


async def test_a_held_voice_line_and_a_held_typed_line_write_in_order():
    rig = Rig()
    now = rig.time.now()
    final = held_final("can I see it too", now)
    rig.held.hold_voice(final, rig.runs.heard(final))
    rig.held.hold_text("and the weather")
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.queued(rig.time.now()))
    await rig.time.advance(2.0)
    voice, typed, assistant = rig.log.records
    assert (voice.channel, voice.person_id, typed.channel) == ("voice", "owner", "text")
    assert rig.responder.calls == [typed]
    assert assistant.speaker == "assistant"


async def test_a_nothing_reply_marks_the_answered_user_turn_off_the_record():
    rig = Rig(voice=FakeVoice(""))
    rig.responder.reply = "<|nothing|>"
    await rig.committed()
    await rig.time.advance(2.0)
    (user,) = rig.log.records
    assert (user.speaker, user.off_record) == ("user", True)


async def test_a_spoken_reply_leaves_the_answered_user_turn_on_the_record():
    rig = Rig()
    await rig.committed()
    await rig.time.advance(2.5)
    user, _ = rig.log.records
    assert user.off_record is False


async def test_the_lines_that_played_in_full_reach_the_responder():
    rig = Rig()
    rig.responder.speech_id = "S1"
    await rig.committed()
    await rig.time.advance(2.5)
    assert rig.responder.lines == ["S1"]
