import asyncio
from pathlib import Path

import pytest

from jarvis.audio.name_gate import NameGate
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AgentAsked,
    AgentFinished,
    AgentQuestion,
    AgentStopped,
    ConversationEnded,
    Event,
    FinalTranscript,
    Injection,
    NameHeard,
    NameHit,
    PartialTranscript,
    ProposalResolved,
    QueueNoted,
    SessionFinished,
    SpeechStarted,
    SpeechStopped,
    SpokenClause,
    StopRequested,
    TurnProvisional,
    TurnStateChanged,
    TurnWithdrawn,
    TypedMode,
    UserTextSubmitted,
    VoiceBargeIn,
)
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.riders import Riders
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.owner import owner
from tests.turns.fakes import (
    EchoVoice,
    FakeConversationStore,
    FakeProposalStore,
    FakeResponder,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeTurnLog,
    PlainMatcher,
    VirtualClock,
    addressed_by_comma,
    proposal,
    settle,
    spoken,
    tokens,
    words,
)

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
REPLY = "One two three four five six seven eight nine ten."
QUESTION = "what is the plan for today?"


async def voice() -> str:
    return "- I speak plainly."


async def until(condition):
    async with asyncio.timeout(5.0):
        while not condition():
            await asyncio.sleep(0.01)


class Rig:
    """A running controller wired to fakes on a virtual clock."""

    def __init__(
        self,
        voice: bool,
        echo_cancel: bool = False,
    ):
        turns = DEFAULTS.turns
        self.time = VirtualClock()
        self.bus = EventBus(asyncio.get_running_loop())
        self.events: list[Event] = []
        self.speech_in = FakeSpeechInput() if voice else None
        self.speech_out = FakeSpeechOutput(self.time)
        self.responder = FakeResponder(self.time, REPLY)
        self.muted = False
        self.turns = FakeTurnLog()
        self.proposals = FakeProposalStore()
        self.conversations = FakeConversationStore()
        self.clock = ConversationClock(
            self.bus,
            self.conversations,
            self.turns,
            self.time.now,
        )
        self.riders = Riders()
        self.responder.riders = self.riders
        self.controller = TurnController(
            turns,
            DEFAULTS.audio.model_copy(update={"echo_cancel": echo_cancel}),
            self.bus,
            self.speech_in,
            self.speech_out,
            TypedMode(),
            SpeakerRuns(owner()),
            self.responder,
            self.riders,
            self.turns,
            self.proposals,
            self.clock,
            NameGate(DEFAULTS.listen, PlainMatcher(), addressed_by_comma),
            self.time.now,
            self.time.sleep,
            muted=lambda: self.muted,
        )
        subscription = self.bus.subscribe(Event)
        opened = asyncio.Event()
        opened.set()

        async def collect():
            async for event in subscription:
                self.events.append(event)

        self.tasks = [
            asyncio.create_task(collect()),
            asyncio.create_task(self.controller.run(opened)),
            asyncio.create_task(self.clock.run()),
        ]

    def of[E](self, kind: type[E]) -> list[E]:
        """Returns the published events of `kind`."""
        return [e for e in self.events if isinstance(e, kind)]

    def states(self) -> list[str]:
        """Returns the sequence of entered states."""
        return [e.new for e in self.of(TurnStateChanged)]

    def publish(self, event: Event):
        """Publishes `event` on the bus."""
        self.bus.publish(event)

    def start_speech(self):
        """Publishes a speech start now."""
        now = self.time.now()
        self.publish(SpeechStarted(ts=now, utterance_id="U-2", onset_ts=now))

    def partial(self, text: str, end: float, punctuation_lag_s: float = 0.0):
        """Publishes a partial transcript of `text` whose last word ends at `end`."""
        self.publish(
            PartialTranscript(
                ts=self.time.now(),
                utterance_id="U-1",
                text=text,
                raw_text=text,
                words=words(text, end),
                tokens=tokens(text, end, punctuation_lag_s),
            )
        )

    async def speak(self, text: str = QUESTION, seconds: float = 1.07) -> float:
        """Speaks `text` for `seconds` and stops; returns the time of the last word end."""
        start = self.time.now()
        self.publish(SpeechStarted(ts=start, utterance_id="U-1", onset_ts=start))
        await self.time.advance(seconds)
        end = self.time.now()
        self.partial(text, end)
        self.publish(SpeechStopped(ts=end, utterance_id="U-1", offset_ts=end))
        self.speech_in.final = FinalTranscript(
            ts=end,
            utterance_id="U-1",
            text=text,
            raw_text=text,
            words=words(text, end),
            tokens=tokens(text, end),
            corrections=[],
            t_start=start,
            t_end=end,
            mean_confidence=None,
        )
        return end

    async def commit(self, after_s: float = 1.1) -> float:
        """Speaks the question and waits `after_s` of silence; returns the last word end."""
        end = await self.speak()
        await self.time.advance(after_s)
        return end


async def advance_until(
    rig: Rig, condition, limit_s: float = 5.0, step_s: float = 0.1, align_s: float = 0.0
):
    """Advances `rig`'s clock in `step_s` steps until `condition` holds or `limit_s` passes.

    `align_s` moves the clock onto the controller's tick grid before the steps begin.
    """
    moved = 0.0
    if align_s:
        await rig.time.advance(align_s)
        await settle()
        moved += align_s
    while not condition() and moved < limit_s:
        await rig.time.advance(step_s)
        await settle()
        moved += step_s
    await until(condition)


@pytest.fixture
async def make():
    rigs: list[Rig] = []

    async def build(voice=True, echo_cancel=False) -> Rig:
        rigs.append(Rig(voice, echo_cancel))
        await settle()
        return rigs[-1]

    yield build
    for task in asyncio.all_tasks() - {asyncio.current_task()}:
        task.cancel()


SESSION_TS = 500.0
SESSION_REF = f"S-1@{SESSION_TS}"


def session_event() -> SessionFinished:
    """Returns the finish of the owner's session `build`, the same event at every call."""
    return SessionFinished(
        ts=SESSION_TS,
        session_id="S-1",
        name="build",
        cwd="/work",
        stage="both",
        report="The plan is on page four.",
    )


async def test_the_reply_starts_at_the_stop_plus_the_start_silence_without_a_tick_wait(make):
    rig = await make()
    end = await rig.speak()
    await rig.time.advance(0.03)
    assert rig.speech_in.transcripts == 0
    await rig.time.advance(0.15)
    assert rig.speech_in.transcripts == 1
    assert rig.responder.anticipated == []
    await rig.time.advance(0.4 - 0.18)
    assert rig.time.now() - end == pytest.approx(0.4)
    assert [spoken(h) for h in rig.responder.anticipated] == [QUESTION]
    assert rig.speech_in.transcripts == 1


async def test_question_starts_the_reply_at_the_pause_and_commits_when_it_is_ready(
    make, closed_pauses
):
    rig = await make()
    await rig.speak()
    await advance_until(rig, lambda: rig.responder.calls, limit_s=2.0, align_s=0.03)
    await rig.time.advance(2.0)
    assert rig.states() == [
        "user_speaking",
        "user_paused",
        "answer_speaking",
        "idle",
    ]
    assert rig.speech_out.said == [("answer", REPLY)]
    user, assistant = rig.turns.records
    assert (user.speaker, user.text, user.end_of_turn_mode) == ("user", QUESTION, "confident")
    assert [spoken(h) for h in rig.responder.anticipated] == [QUESTION]
    assert rig.speech_in.closed == [rig.speech_in.final]
    assert rig.speech_in.flushes == 0
    assert rig.responder.calls == [user]
    assert assistant.text == REPLY
    assert assistant.injected_ids == []
    assert assistant.latency_to_first_audio_ms == pytest.approx(1030, abs=1)
    (pause,) = closed_pauses.lines
    assert (pause["verdict"], pause["outcome"], pause["mode"]) == (
        "commit",
        "committed",
        "confident",
    )
    assert (pause["rule"], pause["turn"]) == ("start-1", user.turn_id)
    assert 1.0 <= float(pause["gap_s"]) < 1.1


async def test_end_without_playback_in_the_window_is_stored_uncensored(make, closed_pauses):
    rig = await make()
    rig.responder.delay_s = 1.6
    await rig.commit()
    await rig.time.advance(1.0)
    assert closed_pauses.lines == []
    await rig.time.advance(0.8)
    (pause,) = closed_pauses.lines
    assert pause["outcome"] == "committed"


async def test_a_resume_while_the_reply_thinks_is_an_uncensored_false_commit(make, closed_pauses):
    rig = await make()
    rig.responder.delay_s = 1.6
    await rig.commit()
    await rig.time.advance(0.3)
    assert rig.speech_out.speaking()
    assert not rig.speech_out.audio_started()
    rig.start_speech()
    await rig.time.advance(0.05)
    (pause,) = closed_pauses.lines
    assert pause["outcome"] == "committed_then_resumed"


async def test_dropping_mid_sentence_returns_to_idle_without_a_commit(make, closed_pauses):
    rig = await make()
    rig.start_speech()
    await rig.time.advance(0.5)
    rig.partial("so what did Knight", rig.time.now())
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert rig.states() == ["user_speaking", "idle"]
    assert rig.speech_in.abandons == 1
    assert rig.turns.records == [] and closed_pauses.lines == []


async def test_dropping_during_a_pause_returns_to_idle_without_a_commit(make, closed_pauses):
    rig = await make()
    rig.responder.start_outcome = "nothing"
    await rig.speak("I would like to know the answers")
    await rig.time.advance(1.0)
    assert rig.controller.state == "user_thinking"
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert rig.states() == ["user_speaking", "user_paused", "user_thinking", "idle"]
    assert rig.turns.records == [] and closed_pauses.lines == []
    assert rig.speech_out.said == []


async def test_speech_after_the_window_opens_a_new_turn(make, closed_pauses):
    rig = await make()
    rig.responder.reply = "Sure."
    await rig.commit()
    await rig.time.advance(1.5)
    rig.start_speech()
    await rig.time.advance(0.05)
    assert rig.controller.state == "user_speaking"
    assert rig.responder.interrupts == 0
    (pause,) = closed_pauses.lines
    assert pause["outcome"] == "committed"


async def test_resume_from_paused_and_from_thinking_writes_resumed_pauses(make, closed_pauses):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.speak("what is the plan for today")
    await rig.time.advance(0.5)
    assert rig.controller.state == "user_paused"
    rig.responder.start_outcome = "nothing"
    await speak_on(rig, "and the budget")
    await rig.time.advance(0.5)
    assert rig.controller.state == "user_thinking"
    rig.start_speech()
    await rig.time.advance(0.05)
    assert rig.states() == [
        "user_speaking",
        "user_paused",
        "user_speaking",
        "user_paused",
        "user_thinking",
        "user_speaking",
    ]
    assert [(p["verdict"], p["outcome"], p["turn"]) for p in closed_pauses.lines] == [
        ("resume", "user_resumed", "None"),
        ("resume", "user_resumed", "None"),
    ]
    assert rig.responder.interrupts == 0


async def test_key_barge_in_clips_the_reply_and_returns_to_idle(make, closed_pauses):
    rig = await make()
    await rig.commit()
    await rig.time.advance(0.43)
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.1)
    assert rig.controller.state == "idle"
    assert rig.states()[-2:] == ["answer_speaking", "idle"]
    _, assistant = rig.turns.records
    assert assistant.text == "One two three four five…"
    assert assistant.was_interrupted
    assert assistant.interrupted_at_fraction == 0.5
    assert assistant.end_of_turn_mode == "barge_in"
    assert rig.responder.interrupts == 1
    await rig.time.advance(1.0)
    assert closed_pauses.lines[0]["outcome"] == "committed"


def name_heard(ts: float, sentence_start_ts: float) -> NameHeard:
    return NameHeard(
        ts=ts,
        utterance_id="U-2",
        hit=NameHit(
            token="Jarvis",
            start_ts=sentence_start_ts,
            end_ts=sentence_start_ts + 0.4,
            sentence_start_ts=sentence_start_ts,
            keep_start_ts=sentence_start_ts,
            confidence=0.9,
        ),
    )


async def test_a_voice_barge_in_while_the_reply_plays_cuts_it_and_opens_the_utterance(make):
    rig = await make(echo_cancel=True)
    rig.responder.reply = " ".join(["word"] * 40)
    await rig.commit()
    await rig.time.advance(2.0)
    assert rig.controller.state == "answer_speaking"
    assert rig.speech_out.is_playing()
    onset = rig.time.now() - 0.1
    rig.publish(VoiceBargeIn(ts=rig.time.now(), utterance_id="U-2", onset_ts=onset))
    rig.publish(SpeechStarted(ts=rig.time.now(), utterance_id="U-2", onset_ts=onset))
    await rig.time.advance(0.1)
    assert rig.controller.state == "user_speaking"
    assert rig.states()[-2:] == ["answer_speaking", "user_speaking"]
    assert rig.controller._utterance._start_ts == onset
    assert rig.turns.records[-1].was_interrupted


async def test_a_name_outside_the_speaking_states_leaves_the_state(make):
    rig = await make(echo_cancel=True)
    await rig.time.advance(0.1)
    rig.publish(name_heard(rig.time.now(), rig.time.now() - 0.4))
    await rig.time.advance(0.5)
    assert rig.controller.state == "idle"
    assert rig.states() == []


async def test_half_duplex_mutes_while_playing_and_for_the_tail(make):
    rig = await make()
    end = await rig.commit()
    await rig.time.advance(0.1)
    assert rig.speech_in.muted == [True]
    await rig.time.advance(end + 1.95 - rig.time.now())
    assert rig.speech_out.is_playing()
    await rig.time.advance(0.15)
    assert not rig.speech_out.is_playing()
    assert rig.speech_in.muted == [True]
    await rig.time.advance(0.4)
    assert rig.speech_in.muted == [True, False]


async def test_a_session_report_is_told_the_moment_the_room_is_idle(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    await rig.time.advance(1.0)
    rig.publish(session_event())
    await rig.time.advance(1.5)
    outcomes = [(e.outcome, e.source_ref) for e in rig.of(ProposalResolved)]
    assert outcomes == [("accepted", SESSION_REF), ("delivered", SESSION_REF)]
    assert rig.speech_out.said[-1] == ("answer", "The plan is on page four.")
    proactive = rig.turns.records[-1]
    assert (proactive.end_of_turn_mode, proactive.task_id) == ("proactive", None)
    assert proactive.humour_types == ["understatement"]
    assert rig.states()[-2:] == ["interjecting", "idle"]
    rig.publish(session_event())
    await rig.time.advance(1.5)
    assert rig.of(ProposalResolved)[-1].outcome == "refused"


async def test_a_finished_agent_is_injected_when_the_room_is_idle(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(AgentFinished(ts=0.0, agent_id="a" * 32, name="tea", report="Three PDFs."))
    await rig.time.advance(1.5)
    assert rig.responder.injected[-1].lines == ["[Agent tea]: finished: Three PDFs."]


async def test_an_agent_question_is_injected_when_the_room_is_idle(make):
    rig = await make()
    await rig.time.advance(1.0)
    question = AgentQuestion(
        question_id="3f9a1c", ts=0.0, question="Which year?", blocking=False, default="2025"
    )
    rig.publish(AgentAsked(ts=0.0, agent_id="a" * 32, name="tea", question=question))
    await rig.time.advance(1.5)
    assert rig.responder.injected[-1].kind == "agent"


async def test_an_agent_stopped_by_a_restart_is_injected_when_the_room_is_idle(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(
        AgentStopped(ts=0.0, agent_id="a" * 32, name="tea", task="Read mails", stopped_ts=5.0)
    )
    await rig.time.advance(1.5)
    assert "stopped by the restart" in rig.responder.injected[-1].lines[0]


async def test_a_session_report_rides_once_with_the_owner_s_turn(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.time.advance(1.0)
    rig.start_speech()
    await rig.time.advance(0.2)
    rig.publish(session_event())
    await rig.commit()
    assert rig.responder.rode[0] == [
        "[Session build]: replied and finished all its work: The plan is on page four."
    ]
    await speak_on(rig, "and more")
    await rig.time.advance(0.7)
    assert rig.responder.rode[1:] and all(lines == [] for lines in rig.responder.rode[1:])
    outcomes = [(e.outcome, e.source_ref) for e in rig.of(ProposalResolved)]
    assert outcomes == [("deferred", SESSION_REF), ("delivered", SESSION_REF)]
    assert rig.responder.injected == []


async def test_speech_before_an_interjection_plays_holds_it_and_keeps_it_delivered(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    rig.responder.delay_s = 0.5
    await rig.time.advance(1.0)
    rig.publish(session_event())
    await rig.time.advance(0.2)
    assert rig.controller.state == "interjecting"
    rig.start_speech()
    await rig.time.advance(0.1)
    assert rig.controller.state == "user_speaking"
    assert rig.responder.held_replies == [(SESSION_REF, "session")]
    assert [note.kind for note in rig.of(QueueNoted)] == ["held_item"]
    await rig.time.advance(1.0)
    resolved = [(e.outcome, e.source_ref) for e in rig.of(ProposalResolved)]
    assert ("delivered", SESSION_REF) in resolved
    rig.publish(session_event())
    await rig.time.advance(0.5)
    assert rig.of(ProposalResolved)[-1].outcome == "refused"


async def test_a_cough_over_an_interjection_leaves_it_to_be_told_once_the_room_is_quiet(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    rig.responder.delay_s = 0.5
    await rig.time.advance(1.0)
    rig.publish(session_event())
    await rig.time.advance(0.2)
    assert rig.controller.state == "interjecting"
    rig.start_speech()
    await rig.time.advance(0.3)
    now = rig.time.now()
    rig.speech_in.final = FinalTranscript(
        ts=now,
        utterance_id="U-2",
        text="",
        raw_text="",
        words=[],
        tokens=[],
        corrections=[],
        t_start=now - 0.3,
        t_end=now,
        mean_confidence=None,
    )
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    rig.responder.delay_s = 0.0
    for _ in range(60):
        await rig.time.advance(1.0)
    assert rig.responder.held_replies == [(SESSION_REF, "session")]
    told = [text for _, text in rig.speech_out.said if "page four" in text]
    assert told == ["The plan is on page four."]
    retold = rig.responder.injected[-1]
    assert retold.lines == [f"[Context]: the reply to {SESSION_REF} stayed unheard"]
    assert rig.controller.state == "idle"


async def test_speech_after_an_interjection_s_audio_ended_is_ordinary_speech(make):
    rig = await make()
    rig.responder.inject_reply = REPLY
    await rig.time.advance(1.0)
    rig.publish(session_event())
    await advance_until(rig, lambda: rig.speech_out.audio_started())
    await rig.time.advance(0.1)
    rig.speech_out._sounded.clear()
    rig.start_speech()
    await rig.time.advance(0.05)
    assert rig.responder.held_replies == []
    assert rig.of(QueueNoted) == []


async def test_speech_before_an_interjection_opens_its_reply_plays_nothing(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    await rig.time.advance(1.0)
    rig.publish(session_event())
    rig.start_speech()
    await rig.time.advance(0.5)
    assert rig.responder.injected == []
    assert rig.speech_out.said == []
    assert [note.text for note in rig.of(QueueNoted)] == ["Held: session waits for a quiet moment"]


async def test_dropping_a_paused_utterance_withdraws_the_provisional_turn(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.time.advance(1.0)
    await rig.speak()
    await rig.time.advance(0.6)
    assert rig.of(TurnProvisional)
    await rig.controller.drop_utterance()
    await settle()
    assert [e.utterance_id for e in rig.of(TurnWithdrawn)] == ["U-1"]


async def test_a_key_stop_at_a_pause_withdraws_the_provisional_turn(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.time.advance(1.0)
    await rig.speak()
    await rig.time.advance(0.6)
    assert rig.of(TurnProvisional)
    await rig.controller.barge_in("key")
    assert rig.controller.state == "idle"
    await settle()
    assert [e.utterance_id for e in rig.of(TurnWithdrawn)] == ["U-1"]


async def test_status_proposal_after_a_second_of_idle_starts_one_turn(make):
    rig = await make()
    await rig.time.advance(1.0)
    status = proposal("status", 2, rig.time.now(), ref="R-1").model_copy(
        update={
            "injection": Injection(
                kind="status",
                lines=["[Context]: The reload succeeded. Continue where you stopped."],
                source_ref="R-1",
            )
        }
    )
    outcome = await rig.controller.propose_speech(status)
    await rig.time.advance(1.0)
    assert outcome == "accepted"
    assert [injection.kind for injection in rig.responder.injected] == ["status"]
    assert rig.turns.records[-1].task_id is None


async def test_deferred_proposal_expires(make):
    rig = await make()
    rig.start_speech()
    await rig.time.advance(0.1)
    expiring = proposal("session", 1, rig.time.now()).model_copy(
        update={"expires_ts": rig.time.now() + 1.0}
    )
    assert await rig.controller.propose_speech(expiring) == "deferred"
    await rig.time.advance(1.2)
    assert [e.outcome for e in rig.of(ProposalResolved)] == ["deferred", "expired"]


async def test_a_conversation_spans_a_long_silence(make):
    rig = await make(voice=False)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="hello"))
    await rig.time.advance(2.0)
    await rig.time.advance(900.0)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="hello again"))
    await rig.time.advance(2.0)
    assert rig.of(ConversationEnded) == []
    assert len({t.conversation_id for t in rig.turns.records}) == 1
    assert len(rig.turns.records) == 4


async def test_typed_text_turn_runs_in_text_mode(make):
    rig = await make(voice=False)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="hello there"))
    await rig.time.advance(2.0)
    user, assistant = rig.turns.records
    assert (user.channel, user.end_of_turn_mode, user.text) == ("text", "text", "hello there")
    assert rig.responder.calls == [user]
    assert (assistant.channel, assistant.bridge_source) == ("text", "none")
    assert assistant.humour_types == ["understatement"]
    assert rig.speech_out.said == [("answer", REPLY)]
    assert rig.states() == ["answer_speaking", "idle"]


async def thinking_rig(make) -> Rig:
    rig = await make()
    rig.responder.delay_s = 6.0
    rig.responder.start_outcome = "words"
    await rig.commit()
    rig.controller._pause.answered()
    await rig.time.advance(2.0)
    assert rig.controller.state == "answer_speaking"
    assert not rig.speech_out.is_playing()
    return rig


async def test_the_stop_takes_its_text_from_the_final_only_in_user_speaking(make):
    rig = await make()
    now = rig.time.now()
    assert not rig.controller.final_carries_stop()
    rig.controller._machine.enter("user_speaking", now)
    assert rig.controller.final_carries_stop()
    rig.controller._guard.started(now)
    assert not rig.controller.final_carries_stop()
    rig.controller._guard.clear()
    rig.controller._machine.enter("answer_speaking", now)
    assert not rig.controller.final_carries_stop()


def stop_speech(rig: Rig) -> float:
    """Publishes a speech stop now and returns its time."""
    now = rig.time.now()
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    return now


def user_texts(rig: Rig) -> list[str]:
    return [record.text for record in rig.turns.records if record.speaker == "user"]


async def test_a_wordless_short_sound_writes_no_turn(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    await rig.time.advance(0.2)
    stop_speech(rig)
    await rig.time.advance(0.7)
    assert rig.speech_in.abandons == 1
    assert user_texts(rig) == [QUESTION]


async def test_a_wordless_short_sound_while_the_mind_thinks_is_a_backchannel(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    await rig.time.advance(0.2)
    now = rig.time.now()
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    await rig.time.advance(0.7)
    assert rig.controller.state == "answer_speaking"
    assert rig.responder.interrupts == 0


def final(text: str, utterance_id: str, start: float, end: float) -> FinalTranscript:
    """Returns the final transcript of `text` said from `start` to `end`."""
    return FinalTranscript(
        ts=end,
        utterance_id=utterance_id,
        text=text,
        raw_text=text,
        words=words(text, end),
        tokens=tokens(text, end),
        corrections=[],
        t_start=start,
        t_end=end,
        mean_confidence=None,
    )


def hold_during_reply(rig: Rig, text: str, utterance_id: str, seconds: float = 0.3):
    """Holds `text` as the speech of `utterance_id`, as the guard holds words heard in a reply."""
    end = rig.time.now()
    held = final(text, utterance_id, end - seconds, end)
    rig.controller._held.hold_voice(held, rig.controller._runs.heard(held))


async def test_words_while_the_mind_thinks_take_the_floor(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    await rig.time.advance(0.4)
    rig.partial("you know how cool Jarvis is", rig.time.now())
    await settle()
    assert rig.controller.state == "user_speaking"
    assert rig.responder.yields == 1
    assert rig.responder.interrupts == 0


async def test_jarvis_stop_while_the_mind_thinks_takes_the_floor_from_its_onset(make):
    rig = await thinking_rig(make)
    onset = rig.time.now()
    rig.start_speech()
    await rig.time.advance(0.4)
    rig.partial("Jarvis, stop.", rig.time.now())
    await settle()
    assert rig.responder.yields == 1
    assert rig.responder.interrupts == 0
    assert rig.controller.state == "user_speaking"
    assert rig.controller._utterance._start_ts == pytest.approx(onset)
    await rig.time.advance(0.1)
    assert [record.speaker for record in rig.turns.records] == ["user"]


async def test_two_held_utterances_reach_one_reply(make):
    rig = await thinking_rig(make)
    hold_during_reply(rig, "okay so it looks at that now", "U-2")
    hold_during_reply(rig, "and then we eat", "U-3")
    await advance_until(rig, lambda: len(rig.responder.calls) == 2, limit_s=10.0)
    await rig.time.advance(3.0)
    assert len(rig.responder.calls) == 2
    turn = rig.responder.calls[-1]
    heard = rig.controller._runs.with_held(turn.utterance_id)
    assert [run.text for run in heard.runs] == ["okay so it looks at that now", "and then we eat"]


async def test_held_speech_while_muted_is_written_with_no_reply(make):
    rig = await thinking_rig(make)
    rig.muted = True
    hold_during_reply(rig, "it is looking now", "U-2")
    await rig.time.advance(8.0)
    assert user_texts(rig) == [QUESTION, "it is looking now"]
    rig.muted = False
    await rig.time.advance(2.0)
    assert len(rig.responder.calls) == 1


async def test_a_key_stop_writes_the_held_speech_and_starts_no_query(make):
    rig = await thinking_rig(make)
    hold_during_reply(rig, "it is looking now", "U-2")
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(3.0)
    assert rig.responder.interrupts == 1
    assert user_texts(rig) == [QUESTION, "it is looking now"]
    assert len(rig.responder.calls) == 1
    assert not rig.controller._held.pending


async def test_a_typed_line_during_a_reply_is_answered_after_it(make):
    rig = await make(voice=False)
    rig.responder.delay_s = 2.0
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="what is the plan?"))
    await rig.time.advance(0.5)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="and the weather"))
    await rig.time.advance(0.5)
    assert rig.responder.interrupts == 0
    await advance_until(rig, lambda: len(rig.responder.calls) == 2, limit_s=10.0)
    turn = rig.responder.calls[-1]
    assert (turn.text, turn.channel) == ("and the weather", "text")
    assert [run.typed for run in rig.controller._runs.with_held(turn.utterance_id).runs] == [True]


async def test_a_typed_line_naming_jarvis_cuts_the_reply(make):
    rig = await make(voice=False)
    rig.responder.delay_s = 2.0
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="what is the plan?"))
    await rig.time.advance(0.5)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="Jarvis, stop."))
    await rig.time.advance(0.1)
    assert rig.responder.interrupts == 1
    assert [turn.text for turn in rig.responder.calls] == ["what is the plan?", "Jarvis, stop."]


async def test_the_words_that_take_the_floor_are_the_corrected_text(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    await settle()
    raw = "what did Jilbo write"
    corrected = "what did Gilboa write"
    rig.publish(
        PartialTranscript(
            ts=rig.time.now(),
            utterance_id="U-2",
            text=corrected,
            raw_text=raw,
            words=words(corrected, rig.time.now()),
            tokens=tokens(raw, rig.time.now()),
        )
    )
    await settle()
    assert rig.controller.state == "user_speaking"
    assert rig.controller._utterance._partial.text == corrected


async def test_a_commit_hands_the_corrected_text_to_the_mind(make):
    rig = await make()
    start = rig.time.now()
    rig.publish(SpeechStarted(ts=start, utterance_id="U-1", onset_ts=start))
    await rig.time.advance(1.07)
    end = rig.time.now()
    raw = "what did Jilbo write about night uncertainty"
    corrected = "what did Gilboa write about Knightian uncertainty"
    rig.publish(
        PartialTranscript(
            ts=end,
            utterance_id="U-1",
            text=corrected,
            raw_text=raw,
            words=words(corrected, end),
            tokens=tokens(raw, end),
        )
    )
    rig.publish(SpeechStopped(ts=end, utterance_id="U-1", offset_ts=end))
    rig.speech_in.final = FinalTranscript(
        ts=end,
        utterance_id="U-1",
        text=corrected,
        raw_text=raw,
        words=words(corrected, end),
        tokens=tokens(raw, end),
        corrections=[],
        t_start=start,
        t_end=end,
        mean_confidence=None,
    )
    await advance_until(rig, lambda: rig.responder.calls)
    user = rig.turns.records[0]
    assert (user.text, user.raw_text) == (corrected, raw)
    assert rig.responder.calls[-1].text == corrected


async def test_a_reply_of_nothing_keeps_the_utterance_open_for_the_rest(make):
    rig = await make()
    rig.responder.start_outcome = "nothing"
    await rig.speak("so what I want to ask is")
    await rig.time.advance(1.0)
    assert rig.controller.state == "user_thinking"
    assert rig.turns.records == []
    rig.responder.start_outcome = "words"
    await speak_on(rig, "the plan for today")
    await advance_until(rig, lambda: rig.responder.calls)
    assert [spoken(h) for h in rig.responder.anticipated] == [
        "so what I want to ask is",
        "the plan for today",
    ]
    assert [t.text for t in rig.turns.records if t.speaker == "user"] == [
        "so what I want to ask is the plan for today"
    ]


async def test_a_reply_of_nothing_closes_the_turn_at_the_silent_close(make):
    rig = await make()
    rig.responder.start_outcome = "nothing"
    rig.responder.reply = "<|nothing|>"
    await rig.speak()
    await rig.time.advance(DEFAULTS.turns.silent_close_s - 0.5)
    assert rig.controller.state == "user_thinking"
    await advance_until(rig, lambda: rig.responder.calls)
    await rig.time.advance(0.5)
    assert [t.text for t in rig.turns.records if t.speaker == "user"] == [QUESTION]
    assert rig.controller.state == "idle"


async def test_a_pause_with_no_words_starts_nothing_and_drops_at_the_silent_close(make):
    rig = await make()
    await rig.speak("")
    await rig.time.advance(1.0)
    assert rig.controller.state == "user_paused"
    assert rig.responder.anticipated == []
    await rig.time.advance(DEFAULTS.turns.silent_close_s)
    assert rig.controller.state == "idle"
    assert rig.speech_in.abandons == 1
    assert rig.turns.records == []


async def test_speech_after_a_words_commit_and_before_its_first_audio_resumes_the_turn(
    make, closed_pauses
):
    rig = await make()
    rig.speech_out.lead_s = 0.3
    await rig.speak()
    await advance_until(rig, lambda: rig.controller.state == "answer_speaking", step_s=0.05)
    await rig.time.advance(0.1)
    assert not rig.speech_out.audio_started()
    rig.start_speech()
    await rig.time.advance(0.05)
    assert rig.controller.state == "user_speaking"
    assert (rig.responder.yields, rig.responder.interrupts) == (1, 0)
    (pause,) = closed_pauses.lines
    assert pause["outcome"] == "committed_then_resumed"


async def test_a_key_stop_while_paused_drops_the_utterance_and_no_reply_plays(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.speak()
    await rig.time.advance(0.5)
    assert rig.controller.state == "user_paused"
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(1.0)
    assert rig.controller.state == "idle"
    assert rig.responder.interrupts == 1
    assert rig.speech_in.abandons == 1
    assert rig.turns.records == [] and rig.speech_out.said == []


async def test_an_addressed_typed_line_while_paused_waits_for_the_spoken_turns_reply(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.speak()
    await rig.time.advance(0.5)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="Jarvis, what time is it?"))
    await rig.time.advance(0.2)
    assert rig.controller.state == "user_paused"
    assert rig.responder.interrupts == 0
    rig.responder.started[-1].mark_ready("words")
    await advance_until(rig, lambda: len(rig.responder.calls) == 2, limit_s=8.0)
    assert [call.text for call in rig.responder.calls] == [QUESTION, "Jarvis, what time is it?"]


async def test_another_typed_line_while_paused_waits_for_the_spoken_turns_reply(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.speak()
    await rig.time.advance(0.5)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="and the weather too"))
    await rig.time.advance(0.2)
    assert rig.controller.state == "user_paused"
    rig.responder.started[-1].mark_ready("words")
    await advance_until(rig, lambda: len(rig.responder.calls) == 2, limit_s=8.0)
    first_call, second_call = rig.responder.calls
    assert first_call.text == QUESTION
    assert second_call.text == "and the weather too"
    users = [t.text for t in rig.turns.records if t.speaker == "user"]
    assert users == [QUESTION, "and the weather too"]


async def speak_on(rig: Rig, extra: str, seconds: float = 1.0) -> float:
    """Speaks `extra` after the words of the utterance so far, as the same utterance."""
    earlier = rig.speech_in.final
    start = rig.time.now()
    rig.publish(SpeechStarted(ts=start, utterance_id="U-1", onset_ts=start))
    await rig.time.advance(seconds)
    end = rig.time.now()
    text = f"{earlier.text} {extra}"
    rig.partial(text, end)
    rig.publish(SpeechStopped(ts=end, utterance_id="U-1", offset_ts=end))
    rig.speech_in.final = earlier.model_copy(
        update={
            "text": text,
            "raw_text": text,
            "words": [*earlier.words, *words(extra, end)],
            "tokens": [*earlier.tokens, *tokens(extra, end)],
            "t_end": end,
        }
    )
    return end


INSTRUCTION = "remind me to call Sam"


class SilentVoice(EchoVoice):
    """Voice that speaks every answer unit except `<|nothing|>`."""

    async def speak(self, units):
        """Yields one clause per answer unit that carries speech."""
        self.last_humour_types = []
        async for unit in units:
            if "<|nothing|>" in unit.text:
                continue
            self.last_humour_types.append("understatement")
            yield SpokenClause(text=unit.text, lane="answer")


async def test_a_reply_that_reaches_a_tool_call_commits_the_turn(make):
    rig = await make()
    rig.responder.start_outcome = "tool"
    await rig.speak(INSTRUCTION)
    await advance_until(rig, lambda: rig.responder.calls)
    (turn,) = rig.responder.calls
    assert turn.text == INSTRUCTION
    assert "user_thinking" not in rig.states()


async def test_interrupt_key_stops_the_mind(make):
    rig = await make()
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.2)
    assert (rig.controller.state, rig.responder.interrupts) == ("idle", 1)
    await rig.commit()
    await rig.time.advance(0.43)
    assert rig.controller.state == "answer_speaking"
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.2)
    assert (rig.controller.state, rig.responder.interrupts) == ("idle", 2)
    assert rig.speech_out.stops >= 1
    rig.responder.start_outcome = None
    await rig.speak("what about the budget")
    await rig.time.advance(0.5)
    assert rig.controller.state == "user_paused"
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.2)
    assert (rig.controller.state, rig.responder.interrupts) == ("idle", 3)
    assert rig.speech_in.abandons == 1
    rig.start_speech()
    await rig.time.advance(0.1)
    assert rig.controller.state == "user_speaking"
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.2)
    assert rig.responder.interrupts == 4
    assert rig.responder.injected == []
