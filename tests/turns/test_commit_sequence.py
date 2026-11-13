import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AnswerUnit,
    FinalTranscript,
    Injection,
    PartialTranscript,
    SpokenClause,
    SpokenResult,
    TurnStateChanged,
    TypedMode,
)
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine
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
    label,
    settle,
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
        self.resolved: list[tuple[str, str | None, str | None]] = []
        self.resolved_at: list[int] = []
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
            self.resolved_fate,
            self.time.now,
            self.time.sleep,
        )

    def resolved_fate(self, thought_id: str, fate: str | None, turn_id: str | None):
        """Records a thought's fate and how many turns the log held when it arrived."""
        self.resolved.append((thought_id, fate, turn_id))
        self.resolved_at.append(len(self.log.records))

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

    def partial(self, text: str) -> PartialTranscript:
        """Returns the last partial of `text` ending now."""
        end = self.time.now()
        return PartialTranscript(
            ts=end,
            utterance_id="U-1",
            text=text,
            words=words(text, end),
            tokens=tokens(text, end),
            audio_end_ts=end,
        )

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
        await self.sequence.commit("confident", self.time.now())
        return end


async def test_commit_enters_answer_speaking_and_records_the_spoken_answer():
    rig = Rig()
    end = await rig.committed()
    assert rig.machine.state == "answer_speaking"
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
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
    rig.runner.start(rig.sequence.voice("T-1", "confident", rig.time.now()))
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


async def test_a_typed_reply_records_its_assistant_turn_as_text():
    rig = Rig()
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.text("what is the plan", rig.time.now()))
    await rig.time.advance(1.0)
    user, assistant = rig.log.records
    assert (user.channel, assistant.channel) == ("text", "text")


async def test_a_voice_commit_hands_the_speech_end_to_the_mind():
    rig = Rig()
    end = rig.final(HEARD)
    rig.pause.open(end)
    rig.machine.enter("user_paused", end)
    await rig.time.advance(0.6)
    await rig.sequence.commit("confident", rig.time.now(), end)
    await rig.time.advance(2.0)
    assert rig.responder.speech_ends == [end]


async def test_a_typed_turn_hands_no_speech_end_to_the_mind():
    rig = Rig()
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.text("what is the plan", rig.time.now()))
    await rig.time.advance(1.0)
    assert rig.responder.speech_ends == [None]


async def test_a_spoken_reply_records_its_assistant_turn_as_voice():
    rig = Rig()
    await rig.committed()
    await rig.time.advance(2.0)
    _, assistant = rig.log.records
    assert assistant.channel == "voice"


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
    await rig.sequence.commit("confident", rig.time.now())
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


SECOND = Injection(kind="second_thought", lines=["[SecondThought]: It is 2019."], source_ref="R-1")


async def test_a_steer_finishes_the_playing_sentence_and_drops_the_waiting_ones():
    rig = Rig()
    rig.responder.more = ["Four five six."]
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is 2019."]
    await rig.committed()
    await rig.time.advance(0.15)
    assert await rig.runner.steer(SECOND) is True
    await rig.time.advance(3.0)
    assert rig.responder.steered_with == [SECOND]
    assert rig.speech_out.said == [("answer", REPLY), ("answer", "Actually, it is 2019.")]
    _, assistant = rig.log.records
    assert assistant.text == f"{REPLY} Actually, it is 2019."
    assert assistant.end_of_turn_mode == "repair"
    assert rig.resolved == [("R-1", "voiced", assistant.turn_id)]
    assert rig.resolved_at == [2]
    assert rig.machine.state == "idle"


async def test_a_steer_answered_with_nothing_leaves_the_first_answer_as_spoken():
    rig = Rig()
    rig.responder.wait_for_steer = True
    await rig.committed()
    await rig.time.advance(0.15)
    assert await rig.runner.steer(SECOND) is True
    await rig.time.advance(3.0)
    _, assistant = rig.log.records
    assert (assistant.text, assistant.end_of_turn_mode) == (REPLY, None)
    assert rig.resolved == [("R-1", "declined", None)]
    assert rig.resolved_at == [2]
    assert rig.machine.state == "idle"


async def test_a_barge_in_before_the_repair_plays_puts_the_thought_back():
    rig = Rig()
    rig.responder.wait_for_steer = True
    await rig.committed()
    await rig.time.advance(0.15)
    assert await rig.runner.steer(SECOND) is True
    await rig.runner.cut()
    await rig.time.advance(3.0)
    assert rig.resolved == [("R-1", None, None)]
    assert rig.resolved_at == [2]
    _, assistant = rig.log.records
    assert assistant.text == "One…"
    assert rig.responder.heard_texts == ["One"]


async def test_nothing_steers_while_the_responder_is_still():
    rig = Rig()
    await rig.committed()
    await rig.time.advance(3.0)
    assert await rig.runner.steer(SECOND) is False
    assert rig.responder.steered_with == []


async def test_a_steer_the_responder_refuses_leaves_the_speech_as_it_is():
    rig = Rig()

    async def refuse(injection):
        return False

    rig.responder.steer = refuse
    await rig.committed()
    await rig.time.advance(0.15)
    assert await rig.runner.steer(SECOND) is False
    await rig.time.advance(3.0)
    _, assistant = rig.log.records
    assert (assistant.text, assistant.end_of_turn_mode) == (REPLY, None)


class SteeredResponder(FakeResponder):
    """Responder that yields each answer of `answers` at the next steer.

    It holds after its reply and after each answer until the next steer, ends at the steer
    after the last answer, and reads as generating from its first unit on.
    """

    def __init__(self, clock: VirtualClock, reply: str, answers: list[str]):
        super().__init__(clock, reply)
        self.answers = answers

    async def _stream(self, reply: str) -> AsyncIterator[AnswerUnit]:
        self.generating = True
        self._steer = asyncio.Event()
        yield AnswerUnit(text=reply)
        for answer in self.answers:
            await self._steer.wait()
            self._steer = asyncio.Event()
            yield AnswerUnit(text=answer)
        await self._steer.wait()


class HookedSpeechOutput(FakeSpeechOutput):
    """Speech output that runs a hook after an utterance plays.

    `after[n]` runs once the `n`-th utterance has played, before `say` returns its result.
    """

    def __init__(self, clock: VirtualClock):
        super().__init__(clock)
        self.after: dict[int, Callable[[], Awaitable[object]]] = {}
        self._says = 0

    async def say(
        self, clauses: AsyncIterator[SpokenClause], utterance_id: str
    ) -> SpokenResult:
        """Plays the utterance, then runs its hook."""
        result = await super().say(clauses, utterance_id)
        self._says += 1
        if self._says in self.after:
            await self.after[self._says]()
        return result


async def test_the_steered_fates_map_to_voiced_declined_and_returned():
    rig = Rig(
        speech=HookedSpeechOutput,
        responder=lambda clock: SteeredResponder(clock, REPLY, ["Actually, it is 2019."]),
    )
    first = SECOND
    second = Injection(kind="second_thought", lines=["[SecondThought]: x"], source_ref="R-2")
    third = Injection(kind="second_thought", lines=["[SecondThought]: y"], source_ref="R-3")
    rig.speech_out.after[3] = lambda: rig.runner.steer(third)
    await rig.committed()
    await rig.time.advance(0.15)
    assert await rig.runner.steer(first) is True
    await rig.time.advance(0.3)
    assert rig.speech_out.current_clause_text() == "Actually, it is 2019."
    assert await rig.runner.steer(second) is True
    await rig.time.advance(3.0)
    assert rig.responder.steered_with == [first, second, third]
    assert rig.speech_out.said == [("answer", REPLY), ("answer", "Actually, it is 2019.")]
    _, assistant = rig.log.records
    assert rig.resolved == [
        ("R-1", "voiced", assistant.turn_id),
        ("R-2", "declined", None),
        ("R-3", None, None),
    ]
    assert rig.resolved_at == [2, 2, 2]
    assert rig.machine.state == "idle"


async def test_an_empty_final_commits_the_last_partial():
    rig = Rig()
    partial = rig.partial(HEARD)
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    end = rig.empty_final()
    rig.pause.open(end)
    rig.machine.enter("user_paused", end)
    await rig.time.advance(0.6)
    await rig.sequence.commit("confident", rig.time.now(), None, partial)
    await rig.time.advance(2.0)
    logger.remove(sink)
    user, assistant = rig.log.records
    assert user.text == HEARD
    assert rig.responder.calls == [user]
    assert assistant.text == REPLY
    assert any(
        "Final transcript empty; committing the last partial (4 words)" in warning
        for warning in warnings
    )


async def test_no_words_at_all_commits_no_turn():
    rig = Rig()
    messages = []
    sink = logger.add(messages.append, level="INFO")
    end = rig.empty_final()
    rig.pause.open(end)
    rig.machine.enter("user_paused", end)
    await rig.time.advance(0.6)
    await rig.sequence.commit("confident", rig.time.now())
    await rig.time.advance(2.0)
    logger.remove(sink)
    assert rig.log.records == []
    assert rig.responder.calls == []
    assert rig.speech_out.said == []
    assert rig.machine.state == "idle"
    assert any("Nothing heard; no turn committed" in message for message in messages)


async def test_a_hold_expired_commit_keeps_the_words_the_final_dropped():
    """The final pass returns none for speech a long held silence follows."""
    rig = Rig()
    partial = rig.partial(HEARD)
    end = rig.empty_final()
    rig.pause.open(end)
    rig.machine.enter("user_thinking", end)
    await rig.time.advance(4.0)
    await rig.sequence.commit("hold_expired", rig.time.now(), None, partial)
    await rig.time.advance(2.0)
    user, assistant = rig.log.records
    assert (user.text, user.end_of_turn_mode) == (HEARD, "hold_expired")
    assert rig.responder.calls == [user]
    assert assistant.text == REPLY
