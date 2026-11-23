import asyncio
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
from loguru import logger

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AnswerUnit,
    FinalTranscript,
    Injection,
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
from jarvis.turns.queued_speech import QueuedSpeech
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
        self.pause = PauseRecorder(self.pauses, clock)
        self.people = FakePeople()
        self.runs = SpeakerRuns(self.people, owner())
        self.held = QueuedSpeech()
        self.resolved: list[tuple[str, str | None, str | None]] = []
        self.resolved_at: list[int] = []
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
            self.resolved_fate,
            self.held,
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
            "confident", self.time.now(), None, self.speech_in.final, -math.inf, None
        )
        return end


async def test_commit_enters_answer_speaking_and_records_the_spoken_answer():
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
    await rig.runner.cut()
    await rig.time.advance(1.0)
    (user,) = rig.log.records
    assert user.speaker == "user"
    assert rig.speech_out.said == []


async def test_a_resume_cut_before_the_answer_writes_only_the_user_turn():
    rig = Rig()
    rig.final(HEARD)
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.voice("T-1", "confident", rig.speech_in.final, rig.time.now()))
    await rig.runner.cut()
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
    await rig.sequence.commit(
        "confident", rig.time.now(), end, rig.speech_in.final, -math.inf, None
    )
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


async def test_two_speakers_write_two_user_turns_and_the_reply_addresses_the_last():
    rig = Rig()
    end = rig.time.now()
    rig.people.by_utterance["U-1"] = [
        label("Alex", end - 2, end - 0.5),
        label("Varga", end - 0.5, end, person_id="PN-L"),
    ]
    await rig.committed()
    await rig.time.advance(2.0)
    alex, varga, assistant = rig.log.records
    assert [(t.person_id, t.text) for t in (alex, varga)] == [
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


def guest_final(text: str, end: float) -> FinalTranscript:
    """Returns the final transcript of `text`, said by a guest for 2 s up to `end`."""
    return FinalTranscript(
        ts=end,
        utterance_id="U-G",
        text=text,
        raw_text=text,
        words=words(text, end),
        tokens=tokens(text, end),
        corrections=[],
        t_start=end - 2.0,
        t_end=end,
        mean_confidence=None,
    )


def hold_guest(rig: Rig, text: str = "can I see it too"):
    """Holds 2 s of a guest's speech ending now."""
    now = rig.time.now()
    rig.people.by_utterance["U-G"] = [label("Guest 1", now - 2.0, now, person_id="PG-1")]
    final = guest_final(text, now)
    rig.held.hold_voice(final, rig.runs.heard(final))


async def test_a_voice_commit_leaves_held_items_for_the_idle_reply():
    rig = Rig()
    hold_guest(rig)
    await rig.time.advance(1.0)
    end = rig.time.now()
    rig.people.by_utterance["U-1"] = [label("Alex", end - 2.0, end)]
    await rig.committed()
    await rig.time.advance(2.0)
    request, assistant = rig.log.records
    gate = OwnerTurn(rig.log, rig.runs)
    assert await gate.refusal(request.turn_id) is None
    assert rig.responder.calls == [request]
    assert rig.held.pending
    assert assistant.speaker == "assistant"
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.queued(rig.time.now()))
    await rig.time.advance(2.0)
    guest = next(record for record in rig.log.records if record.person_id == "PG-1")
    assert await gate.refusal(guest.turn_id) is not None
    assert not rig.held.pending


async def test_a_held_guest_line_before_a_held_typed_line_stays_the_guests():
    rig = Rig()
    hold_guest(rig)
    rig.held.hold_text("and the weather")
    rig.machine.enter("answer_speaking", rig.time.now())
    rig.runner.start(rig.sequence.queued(rig.time.now()))
    await rig.time.advance(2.0)
    guest, typed, assistant = rig.log.records
    gate = OwnerTurn(rig.log, rig.runs)
    assert (guest.person_id, typed.channel) == ("PG-1", "text")
    assert await gate.refusal(guest.turn_id) is not None
    assert await gate.refusal(typed.turn_id) is None
    assert rig.responder.calls == [typed]


async def test_a_failed_write_returns_the_held_items_to_the_hold():
    rig = Rig()
    rig.held.hold_text("and the weather")

    async def broken(record):
        raise RuntimeError("disk full")

    rig.log.append = broken
    with pytest.raises(RuntimeError):
        await rig.sequence.write_held(rig.time.now())
    assert rig.held.take() == ["and the weather"]


async def test_the_commit_reads_the_runs_after_the_sentence_labels_settle():
    rig = Rig()
    end = rig.time.now()
    released = asyncio.Event()

    async def settled(utterance_id: str):
        await released.wait()
        rig.people.by_utterance[utterance_id] = [label("Alex", end - 2.0, end)]

    rig.people.settled = settled
    await rig.committed()
    await rig.time.advance(1.0)
    assert rig.log.records == []
    released.set()
    await rig.time.advance(2.0)
    assert rig.log.records[0].person_id == "owner"


async def test_the_reply_starts_while_the_sentence_labels_are_pending():
    rig = Rig()
    released = asyncio.Event()

    async def settled(utterance_id: str):
        await released.wait()

    rig.people.settled = settled
    await rig.committed()
    await rig.time.advance(1.0)
    assert [call.text for call in rig.responder.calls] == [HEARD]
    assert rig.speech_out.said == [("answer", REPLY)]
    assert rig.log.records == []
    released.set()
    await rig.time.advance(2.0)
    assert [record.speaker for record in rig.log.records] == ["user", "assistant"]


async def test_an_owner_gated_call_in_the_reply_is_judged_on_the_settled_labels():
    rig = Rig()
    end = rig.time.now()
    released = asyncio.Event()

    async def settled(utterance_id: str):
        await released.wait()
        rig.people.by_utterance[utterance_id] = [
            label("Guest 1", end - 2.0, end, person_id="PG-1", band="known")
        ]

    rig.people.settled = settled
    await rig.committed()
    await rig.time.advance(1.0)
    (started,) = rig.responder.calls
    gate = OwnerTurn(rig.log, rig.runs)
    judged = asyncio.create_task(gate.refusal(started.turn_id))
    await rig.time.advance(0.5)
    assert not judged.done()
    released.set()
    await rig.time.advance(2.0)
    assert await judged is not None
    assert rig.log.records[0].person_id == "PG-1"


def guest_then_owner(rig: Rig):
    end = rig.time.now()
    rig.people.by_utterance["U-1"] = [
        label("Guest 1", end - 0.8, end - 0.4, person_id="PG-1"),
        label("Alex", end - 0.4, end),
    ]


async def test_a_guests_request_in_a_commit_refuses_the_turn_despite_the_owners_trailing_words():
    rig = Rig()
    guest_then_owner(rig)
    await rig.committed()
    await rig.time.advance(2.0)
    request = rig.responder.calls[0]
    assert request.person_id == "owner"
    assert await OwnerTurn(rig.log, rig.runs).refusal(request.turn_id) is not None


async def test_a_guests_request_in_an_act_turn_refuses_the_turn():
    rig = Rig()
    guest_then_owner(rig)
    rig.final(HEARD)
    rig.runs.expect("T-act")
    await rig.sequence.act("T-act", rig.speech_in.final, -math.inf)
    assert await OwnerTurn(rig.log, rig.runs).refusal("T-act") is not None


async def test_an_act_waits_for_the_labels_of_a_complete_last_sentence():
    rig = Rig()
    settled: list[str] = []

    async def settle(utterance_id: str):
        settled.append(utterance_id)

    rig.people.settled = settle
    rig.final("what is the plan.")
    rig.runs.expect("T-a")
    await rig.sequence.act("T-a", rig.speech_in.final, -math.inf)
    assert settled == ["U-1"]
    end = rig.time.now()
    rig.people.by_utterance["U-1"] = [label("Alex", end - 2.0, end + 1.0)]
    rig.runs.expect("T-b")
    await rig.sequence.act("T-b", rig.speech_in.final, -math.inf)
    assert settled == ["U-1"]
