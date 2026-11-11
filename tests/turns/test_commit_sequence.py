import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AnswerUnit,
    FinalTranscript,
    Heard,
    SpokenClause,
    ThinkingParagraph,
    TurnStateChanged,
    TypedMode,
)
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner
from tests.turns.fakes import (
    FakeConversationStore,
    FakePauseLog,
    FakePeople,
    FakeResponder,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeTurnLog,
    FakeVoice,
    RecordingBus,
    VirtualClock,
    heard,
    label,
    settle,
    spoken,
    tokens,
    words,
)
from tests.voice.test_voice import RESULT, make_voice

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = CONFIG.turns
REPLY = "One two three."
HEARD = "what is the plan"
THOUGHT = "I am weighing the two urns here. "


class Rig:
    """A commit sequence wired to fakes on a virtual clock."""

    def __init__(
        self,
        voice: FakeVoice | None = None,
        speech: Callable[[VirtualClock], FakeSpeechOutput] | None = None,
    ):
        self.time = VirtualClock()
        self.bus = RecordingBus()
        self.log = FakeTurnLog()
        self.speech_in = FakeSpeechInput()
        self.speech_out = speech(self.time) if speech is not None else FakeSpeechOutput(self.time)
        self.responder = FakeResponder(self.time, REPLY)
        self.typed = TypedMode()
        if voice is not None:
            self.responder.voice = voice
        self.machine = TurnStateMachine(self.bus, self.time.now(), lambda: None)
        self.runner = ReplyRunner(
            self.machine, self.speech_out, self.responder, self.time.now
        )
        clock = ConversationClock(
            TURNS, self.bus, FakeConversationStore(), self.log, self.time.now, self.time.sleep
        )
        recorder = self.recorder = TurnRecorder(
            self.log, self.bus, clock, "voice", self.time.now
        )
        self.pauses = FakePauseLog()
        self.pause = PauseRecorder(
            TURNS, self.speech_in, self.pauses, clock, None, TURNS.eot.resume_window_ms
        )
        self.people = FakePeople()
        self.sequence = CommitSequence(
            self.machine,
            self.runner,
            recorder,
            self.pause,
            self.speech_in,
            SpeakerRuns(self.people, owner()),
            self.speech_out,
            self.typed,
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
        await self.sequence.commit("confident", self.time.now(), heard(HEARD))
        return end


class ThinkingVoice(FakeVoice):
    """Voice that speaks a phrase from the thinking, then the answer past that phrase."""

    def __init__(self, phrase: str, worded: str):
        super().__init__(worded)
        self.phrase = phrase

    async def speak(
        self, opener: str | None, heard: Heard, mind_events: AsyncIterator[AnswerUnit]
    ) -> AsyncIterator[SpokenClause]:
        """Yields one phrase per thinking paragraph, then each answer unit."""
        self.calls.append((opener, spoken(heard)))
        if opener:
            yield SpokenClause(text=opener, lane="bridge", opener=True)
        async for event in mind_events:
            if isinstance(event, ThinkingParagraph):
                yield SpokenClause(text=self.phrase, lane="answer")
            elif isinstance(event, AnswerUnit):
                text = self.worded
                while text.lower().startswith(self.phrase.lower()):
                    text = text[len(self.phrase) :].lstrip(" ,.")
                yield SpokenClause(text=text, lane="answer")


async def test_commit_enters_answer_speaking_and_records_the_spoken_answer():
    rig = Rig()
    end = await rig.committed()
    assert rig.machine.state == "answer_speaking"
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert rig.responder.prepared == [(user.conversation_id, HEARD)]
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == [("answer", REPLY)]
    assert assistant.text == REPLY
    assert (assistant.bridge_source, assistant.bridge_text) == ("none", None)
    assert assistant.latency_to_first_audio_ms == pytest.approx(600, abs=1)
    assert end < assistant.t_start
    assert assistant.injected_ids == ["M-1"]
    assert [e.new for e in rig.bus.of(TurnStateChanged)][-2:] == [
        "answer_speaking",
        "idle",
    ]
    await rig.pause.watch(rig.time.now(), False)
    (pause,) = rig.pauses.records
    assert (pause.verdict, pause.outcome, pause.turn_id) == ("commit", "committed", user.turn_id)


async def test_the_opening_line_plays_first_and_the_answer_does_not_repeat_it():
    opening = "Taking up the plan."
    worded = "It is settled."
    rig = Rig(voice=FakeVoice(worded, opening=opening))
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert rig.responder.voice.opened == [HEARD]
    assert rig.speech_out.said == [("bridge", opening), ("answer", worded)]
    assert assistant.text == f"{opening} {worded}"
    assert assistant.latency_to_first_audio_ms <= 700
    assert rig.machine.state == "idle"


async def test_an_empty_opening_line_leaves_the_turn_silent_until_the_thinking():
    phrase = "Two urns, it seems."
    worded = "The first holds more."
    rig = Rig(voice=ThinkingVoice(phrase, worded))
    rig.responder.thinking = THOUGHT
    rig.responder.reply = worded
    await rig.committed()
    await rig.time.advance(2.0)
    assert rig.responder.voice.opened == [HEARD]
    assert rig.speech_out.said == [
        ("answer", phrase),
        ("answer", "The first holds more."),
    ]


async def test_a_greeting_opens_with_the_line_and_adds_nothing():
    opening = "Evening, Denis."
    rig = Rig(voice=FakeVoice("", opening=opening))
    rig.responder.reply = ""
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert rig.speech_out.said == [("bridge", opening)]
    assert assistant.text == opening


async def test_a_turn_that_needs_the_mute_tool_still_reaches_the_mind():
    opening = "Of course."
    acknowledgement = "I'll stop listening."
    rig = Rig(voice=FakeVoice(acknowledgement, opening=opening))
    await rig.committed()
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == [("bridge", opening), ("answer", acknowledgement)]
    assert assistant.text == f"{opening} {acknowledgement}"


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


async def test_the_mind_starts_at_commit_before_any_speech():
    rig = Rig()
    rig.responder.delay_s = 0.5
    await rig.committed()
    await settle()
    assert len(rig.responder.calls) == 1
    assert rig.speech_out.said == []
    await rig.time.advance(2.0)
    assert rig.speech_out.said == [("answer", REPLY)]


async def test_a_greeting_with_no_thinking_speech_stays_silent():
    rig = Rig()
    rig.responder.reply = ""
    await rig.committed()
    await rig.time.advance(2.0)
    (user,) = rig.log.records
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == []
    assert rig.machine.state == "idle"


async def test_the_first_sound_is_the_thinking_phrase_and_the_answer_follows():
    phrase = "Two urns, it seems."
    worded = "Two urns, it seems. The first holds more."
    rig = Rig(voice=ThinkingVoice(phrase, worded))
    rig.responder.thinking = THOUGHT
    rig.responder.reply = worded
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert rig.speech_out.said == [
        ("answer", phrase),
        ("answer", "The first holds more."),
    ]
    assert assistant.text == "Two urns, it seems. The first holds more."
    assert rig.speech_out.said[1][1] != phrase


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
    rig.runner.start(rig.sequence.voice("T-1", "confident", heard(HEARD), rig.time.now()))
    await rig.runner.cut()
    await rig.time.advance(1.0)
    (user,) = rig.log.records
    assert user.speaker == "user"
    assert rig.speech_out.said == []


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


async def test_a_typed_turn_sets_the_typed_flag_and_the_next_spoken_turn_clears_it():
    rig = Rig()
    assert not rig.typed.on
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.text("what is the plan", rig.time.now()))
    await rig.time.advance(1.0)
    assert rig.typed.on
    await rig.committed()
    await rig.time.advance(2.0)
    assert not rig.typed.on


class HeardVoice(FakeVoice):
    """Voice that keeps the `Heard` of each opening."""

    def __init__(self, worded: str):
        super().__init__(worded)
        self.heard: list[Heard] = []

    async def opening(self, heard: Heard) -> str:
        """Records `heard` and returns no line."""
        self.heard.append(heard)
        return await super().opening(heard)


async def test_a_typed_turn_reaches_the_voice_as_a_typed_run():
    voice = HeardVoice(REPLY)
    rig = Rig(voice)
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.text("what is the plan", rig.time.now()))
    await rig.time.advance(1.0)
    assert [heard.typed for heard in voice.heard] == [True]
    assert [run.text for run in voice.heard[0].runs] == ["what is the plan"]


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
    line = "You've hit the Claude usage limit, Denis. I'll start again after 3:15am."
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


async def test_the_answer_waits_for_the_flush_and_the_user_write():
    rig = Rig()

    async def slow_flush():
        await rig.time.sleep(0.8)
        return rig.speech_in.final

    written = rig.recorder.voice_user

    async def slow_write(turn_id, mode, final, heard):
        await rig.time.sleep(0.8)
        return await written(turn_id, mode, final, heard)

    rig.speech_in.flush = slow_flush
    rig.recorder.voice_user = slow_write
    end = rig.final(HEARD)
    rig.pause.open(end)
    rig.machine.enter("user_paused", end)
    await rig.time.advance(0.6)
    started = time.monotonic()
    await rig.sequence.commit("confident", rig.time.now(), heard(HEARD))
    await settle()
    assert time.monotonic() - started < 0.15
    assert rig.speech_out.said == []
    assert rig.log.records == []
    await rig.time.advance(3.0)
    user, assistant = rig.log.records
    assert (user.text, assistant.text) == (HEARD, REPLY)
    assert rig.speech_out.said == [("answer", REPLY)]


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


async def test_a_mind_that_fails_after_a_sentence_records_the_connection_line_after_it():
    rig = Rig(voice=FakeVoice("The plan is settled."))
    rig.responder.reply = "The mind says so."
    rig.responder.error = ConnectionTroubleError("connection dropped")
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert rig.speech_out.said == [
        ("answer", "The plan is settled."),
        ("answer", "The connection dropped."),
    ]
    assert assistant.text == "The plan is settled. The connection dropped."
    assert assistant.was_interrupted


async def test_a_voice_that_loses_its_connection_keeps_one_line_and_records_failure():
    class TroubleVoice(FakeVoice):
        connection_trouble = True

    rig = Rig(voice=TroubleVoice("One sentence."))
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert rig.speech_out.said == [("answer", "One sentence.")]
    assert (assistant.text, assistant.was_interrupted) == ("One sentence.", True)
    assert rig.machine.state == "idle"


async def test_a_pause_close_that_raises_leaves_the_reply_running():
    rig = Rig()

    async def broken(*args):
        raise RuntimeError("pause log broke")

    rig.pause.close = broken
    await rig.committed()
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert (user.speaker, assistant.text) == ("user", REPLY)
    assert rig.machine.state == "idle"


DRAFT = "So, the plan."
FRESH = "Taking up the plan."
WORDED = "It is settled."


async def drafted_rig(tmp_path, *voice_asks):
    """Returns a rig on a real voice whose first query answers one `DRAFT`, and the voice."""
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=DRAFT), RESULT], *voice_asks)
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    rig = Rig(voice=voice)
    rig.responder.reply = WORDED
    return rig, voice


async def answered(rig: Rig):
    """Advances the rig until the assistant turn is written."""
    for _ in range(50):
        if len(rig.log.records) == 2:
            return
        await rig.time.advance(1.0)


async def test_a_covered_draft_is_the_turns_first_sound(tmp_path):
    rig, voice = await drafted_rig(tmp_path, [TextDelta(text=WORDED), RESULT])
    voice.draft(heard(HEARD))
    await rig.committed()
    await answered(rig)
    await voice.close()
    _, assistant = rig.log.records
    assert rig.speech_out.said == [("bridge", DRAFT), ("answer", WORDED)]
    assert assistant.text == f"{DRAFT} {WORDED}"


async def test_a_discarded_draft_reaches_no_turn_record(tmp_path):
    rig, voice = await drafted_rig(
        tmp_path, [TextDelta(text=FRESH), RESULT], [TextDelta(text=WORDED), RESULT]
    )
    voice.draft(heard(HEARD))
    await settle()
    voice.discard_draft()
    await rig.committed()
    await answered(rig)
    await voice.close()
    assert rig.speech_out.said == [("bridge", FRESH), ("answer", WORDED)]
    assert all(DRAFT not in record.text for record in rig.log.records)


async def test_a_nothing_draft_leaves_the_minds_answer_running(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice", [TextDelta(text="<|nothing|>"), RESULT], [TextDelta(text=WORDED), RESULT]
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    rig = Rig(voice=voice)
    rig.responder.reply = WORDED
    voice.draft(heard(HEARD))
    await rig.committed()
    await answered(rig)
    await voice.close()
    user, assistant = rig.log.records
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == [("answer", WORDED)]
    assert assistant.text == WORDED


async def test_two_speakers_write_two_user_turns_and_the_reply_addresses_the_last():
    rig = Rig()
    end = rig.time.now()
    rig.people.by_utterance["U-1"] = [
        label("Denis", end - 2, end - 0.5),
        label("Varga", end - 0.5, end, person_id="PN-L"),
    ]
    await rig.committed()
    await rig.time.advance(2.0)
    denis, varga, assistant = rig.log.records
    assert [(t.person_id, t.text) for t in (denis, varga)] == [
        ("owner", "what is"),
        ("PN-L", "the plan"),
    ]
    assert rig.responder.calls == [varga]
    assert (assistant.speaker, assistant.addressee_id) == ("assistant", "PN-L")


async def test_a_nothing_opening_and_a_nothing_answer_end_the_turn_unspoken(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="<|nothing|>"), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    rig = Rig(voice=voice)
    rig.responder.reply = "<|nothing|>"
    voice.draft(heard(HEARD))
    await rig.committed()
    await rig.time.advance(5.0)
    await voice.close()
    (user,) = rig.log.records
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == []
    assert rig.machine.state == "idle"
