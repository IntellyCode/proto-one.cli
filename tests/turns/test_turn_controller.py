import asyncio
from pathlib import Path

import pytest
from loguru import logger

from jarvis.audio.name_gate import NameGate
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    ConversationEnded,
    Event,
    FinalTranscript,
    Injection,
    NameHeard,
    NameHit,
    PartialTranscript,
    ProposalPort,
    ProposalResolved,
    QueueNoted,
    SpeechStarted,
    SpeechStopped,
    SpokenClause,
    StopRequested,
    ThoughtPassed,
    ThoughtResolved,
    TurnProvisional,
    TurnStateChanged,
    TurnWithdrawn,
    TypedMode,
    UserTextSubmitted,
    VoiceBargeIn,
    WorkerEvent,
    WorkerNotice,
)
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.riders import Riders
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.owner import owner
from tests.turns.fakes import (
    EchoVoice,
    FakeConversationStore,
    FakeFaceSource,
    FakePauseLog,
    FakePeople,
    FakeProposalStore,
    FakeResponder,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeThoughts,
    FakeTurnLog,
    PlainMatcher,
    VirtualClock,
    human,
    label,
    proposal,
    settle,
    spoken,
    thought,
    tokens,
    words,
)

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
REPLY = "One two three four five six seven eight nine ten."
QUESTION = "what is the plan for today?"


class LedgerProposalStore(FakeProposalStore):
    """Proposal store whose delivery ledger is empty."""

    async def delivered_refs(self, since: float) -> set[str]:
        """Returns no delivered refs."""
        return set()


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
        quiet: bool,
        idle_s: int,
        cut_in: bool = False,
        echo_cancel: bool = False,
    ):
        turns = DEFAULTS.turns
        self.time = VirtualClock()
        self.bus = EventBus(asyncio.get_running_loop())
        self.events: list[Event] = []
        self.unpresented: list[str] = []
        self.speech_in = FakeSpeechInput() if voice else None
        self.speech_out = FakeSpeechOutput(self.time)
        self.faces = FakeFaceSource(self.time, None) if voice else None
        self.responder = FakeResponder(self.time, REPLY)
        self.thoughts = FakeThoughts()
        self.people = FakePeople()
        self.muted = False
        self.turns = FakeTurnLog()
        self.pauses = FakePauseLog()
        self.proposals = LedgerProposalStore()
        self.conversations = FakeConversationStore()
        self.clock = ConversationClock(
            turns.model_copy(update={"conversation_idle_s": idle_s}),
            self.bus,
            self.conversations,
            self.turns,
            self.time.now,
            self.time.sleep,
        )
        self.riders = Riders()
        self.responder.riders = self.riders
        self.controller = TurnController(
            turns,
            DEFAULTS.audio.model_copy(
                update={"echo_cancel": echo_cancel}
            ),
            DEFAULTS.heartbeat,
            self.bus,
            self.speech_in,
            self.speech_out,
            TypedMode(),
            SpeakerRuns(self.people, owner()),
            self.faces,
            self.responder,
            self.thoughts,
            self.riders,
            self.turns,
            self.pauses,
            self.proposals,
            self.clock,
            lambda now: quiet,
            NameGate(DEFAULTS.listen, PlainMatcher()),
            self.time.now,
            self.time.sleep,
            cut_in=cut_in,
            unpresented=self.unpresented.append,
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

    async def commit(self, after_s: float = 0.7) -> float:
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

    async def build(
        voice=True,
        quiet=False,
        idle_s=600,
        cut_in=False,
        echo_cancel=False,
    ) -> Rig:
        rigs.append(
            Rig(
                voice,
                quiet,
                idle_s,
                cut_in,
                echo_cancel,
            )
        )
        await settle()
        return rigs[-1]

    yield build
    for task in asyncio.all_tasks() - {asyncio.current_task()}:
        task.cancel()


def worker_event(ts: float, status="done", priority=3) -> WorkerEvent:
    return WorkerEvent(
        ts=ts,
        task_id="K-1",
        conversation_id=None,
        origin_turn_id=None,
        status=status,
        effort="low",
        summary="Find the plan",
        speech="The plan is on page four." if status in ("done", "waiting") else None,
        detail=None,
        sources=[],
        priority=priority,
        cost_usd=None,
        error=None if status in ("done", "waiting") else "timeout",
    )


async def test_controller_satisfies_proposal_port(make):
    rig = await make()
    port: ProposalPort = rig.controller
    assert port.state == "idle"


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


async def test_question_starts_the_reply_at_the_pause_and_commits_when_it_is_ready(make):
    rig = await make()
    end = await rig.speak()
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
    assert assistant.injected_ids == ["M-1"]
    assert assistant.latency_to_first_audio_ms == pytest.approx(430, abs=1)
    (pause,) = rig.pauses.records
    assert (pause.verdict, pause.outcome, pause.end_of_turn_mode) == (
        "commit",
        "committed",
        "confident",
    )
    assert (pause.rule_version, pause.turn_id) == ("start-1", user.turn_id)
    assert pause.started_ts == end
    assert 0.4 <= pause.ended_ts - end < 0.5


async def test_end_without_playback_in_the_window_is_stored_uncensored(make):
    rig = await make()
    rig.responder.delay_s = 1.6
    await rig.commit()
    await rig.time.advance(1.0)
    assert rig.pauses.records == []
    await rig.time.advance(0.8)
    (pause,) = rig.pauses.records
    assert (pause.outcome, pause.censored) == ("committed", False)


async def test_a_resume_while_the_reply_thinks_is_an_uncensored_false_commit(make):
    rig = await make()
    rig.responder.delay_s = 1.6
    await rig.commit()
    await rig.time.advance(0.3)
    assert rig.speech_out.speaking()
    assert not rig.speech_out.audio_started()
    rig.start_speech()
    await rig.time.advance(0.05)
    (pause,) = rig.pauses.records
    assert (pause.outcome, pause.censored) == ("committed_then_resumed", False)


async def test_dropping_mid_sentence_returns_to_idle_without_a_commit(make):
    rig = await make()
    rig.start_speech()
    await rig.time.advance(0.5)
    rig.partial("so what did Knight", rig.time.now())
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert rig.states() == ["user_speaking", "idle"]
    assert rig.speech_in.abandons == 1
    assert rig.turns.records == [] and rig.pauses.records == []


async def test_dropping_during_a_pause_returns_to_idle_without_a_commit(make):
    rig = await make()
    rig.responder.start_outcome = "nothing"
    await rig.speak("I would like to know the answers")
    await rig.time.advance(1.0)
    assert rig.controller.state == "user_thinking"
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert rig.states() == ["user_speaking", "user_paused", "user_thinking", "idle"]
    assert rig.turns.records == [] and rig.pauses.records == []
    assert rig.speech_out.said == []


async def test_speech_after_the_window_opens_a_new_turn(make):
    rig = await make()
    rig.responder.reply = "Sure."
    await rig.commit()
    await rig.time.advance(1.5)
    rig.start_speech()
    await rig.time.advance(0.05)
    assert rig.controller.state == "user_speaking"
    assert rig.responder.interrupts == 0
    (pause,) = rig.pauses.records
    assert pause.outcome == "committed"


async def test_resume_from_paused_and_from_thinking_writes_resumed_pauses(make):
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
    assert [(p.verdict, p.outcome, p.turn_id) for p in rig.pauses.records] == [
        ("resume", "user_resumed", None),
        ("resume", "user_resumed", None),
    ]
    assert rig.responder.interrupts == 0


async def test_key_barge_in_clips_the_reply_and_returns_to_idle(make):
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
    assert rig.pauses.records[0].outcome == "committed"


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
    await rig.time.advance(end + 1.35 - rig.time.now())
    assert rig.speech_out.is_playing()
    await rig.time.advance(0.15)
    assert not rig.speech_out.is_playing()
    assert rig.speech_in.muted == [True]
    await rig.time.advance(0.4)
    assert rig.speech_in.muted == [True, False]


async def test_worker_result_is_told_the_moment_the_room_is_idle(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(1.5)
    outcomes = [(e.outcome, e.source_ref) for e in rig.of(ProposalResolved)]
    assert outcomes == [("accepted", "K-1"), ("delivered", "K-1")]
    assert rig.speech_out.said[-1] == ("answer", "The plan is on page four.")
    proactive = rig.turns.records[-1]
    assert (proactive.end_of_turn_mode, proactive.task_id) == ("proactive", "K-1")
    assert proactive.humour_types == ["understatement"]
    assert rig.states()[-2:] == ["interjecting", "idle"]
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(1.5)
    assert rig.of(ProposalResolved)[-1].outcome == "refused"


async def test_a_worker_result_rides_once_with_the_owner_s_turn(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.time.advance(1.0)
    rig.start_speech()
    await rig.time.advance(0.2)
    rig.publish(worker_event(rig.time.now()))
    await rig.commit()
    assert rig.responder.rode[0] == ['[Task]: finished "Find the plan"\nThe plan is on page four.']
    await speak_on(rig, "and more")
    await rig.time.advance(0.7)
    assert rig.responder.rode[1:] and all(lines == [] for lines in rig.responder.rode[1:])
    outcomes = [(e.outcome, e.source_ref) for e in rig.of(ProposalResolved)]
    assert outcomes == [("deferred", "K-1"), ("delivered", "K-1")]
    assert rig.responder.injected == []


async def test_speech_before_an_interjection_plays_holds_it_and_keeps_it_delivered(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    rig.responder.delay_s = 0.5
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(0.2)
    assert rig.controller.state == "interjecting"
    rig.start_speech()
    await rig.time.advance(0.1)
    assert rig.controller.state == "user_speaking"
    assert rig.responder.held_replies == [("K-1", "task")]
    assert [note.kind for note in rig.of(QueueNoted)] == ["held_item"]
    await rig.time.advance(1.0)
    assert ("delivered", "K-1") in [(e.outcome, e.source_ref) for e in rig.of(ProposalResolved)]
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(0.5)
    assert rig.of(ProposalResolved)[-1].outcome == "refused"


async def test_a_cough_over_an_interjection_leaves_it_to_be_told_once_the_room_is_quiet(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    rig.responder.delay_s = 0.5
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(0.2)
    assert rig.controller.state == "interjecting"
    rig.start_speech()
    await rig.time.advance(0.3)
    now = rig.time.now()
    rig.speech_in.final = FinalTranscript(
        ts=now, utterance_id="U-2", text="", raw_text="", words=[], tokens=[], corrections=[],
        t_start=now - 0.3, t_end=now, mean_confidence=None,
    )
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    rig.responder.delay_s = 0.0
    for _ in range(60):
        await rig.time.advance(1.0)
    assert rig.responder.held_replies == [("K-1", "task")]
    told = [text for _, text in rig.speech_out.said if "page four" in text]
    assert told == ["The plan is on page four."]
    retold = rig.responder.injected[-1]
    assert retold.lines == ["[Context]: the reply to K-1 stayed unheard"]
    assert rig.controller.state == "idle"


async def test_speech_after_an_interjection_s_audio_ended_is_ordinary_speech(make):
    rig = await make()
    rig.responder.inject_reply = REPLY
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now()))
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
    rig.publish(worker_event(rig.time.now()))
    rig.start_speech()
    await rig.time.advance(0.5)
    assert rig.responder.injected == []
    assert rig.speech_out.said == []
    assert [note.text for note in rig.of(QueueNoted)] == [
        "Held: task waits for a quiet moment"
    ]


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


async def test_worker_failure_reaches_the_responder_as_a_task_line(make):
    rig = await make()
    rig.responder.inject_reply = "The research failed."
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now(), status="failed", priority=2))
    await rig.time.advance(1.0)
    (injected,) = rig.responder.injected
    assert (injected.kind, injected.source_ref) == ("task", "K-1")
    assert injected.lines == ['[Task]: failed "Find the plan": timeout']
    assert rig.speech_out.said == [("answer", "The research failed.")]


async def test_a_waiting_round_is_proposed_like_a_done_one(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now(), status="waiting"))
    await rig.time.advance(1.0)
    (injected,) = rig.responder.injected
    assert injected.lines == [
        '[Task]: answered and stays with you "Find the plan"\nThe plan is on page four.'
    ]
    assert rig.speech_out.said == [("answer", "The plan is on page four.")]


async def test_a_quiet_event_raises_no_proposal(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(
        worker_event(rig.time.now()).model_copy(update={"quiet": True, "speech": None})
    )
    await rig.time.advance(1.0)
    assert rig.responder.injected == []


async def test_a_worker_question_is_proposed(make):
    rig = await make()
    rig.responder.inject_reply = "It is in the notes."
    await rig.time.advance(1.0)
    rig.publish(
        WorkerNotice(
            ts=rig.time.now(),
            task_id="K-1",
            core="Core 1",
            kind="question",
            text="Which file?",
            question_id="Q-7",
        )
    )
    await rig.time.advance(1.0)
    (injected,) = rig.responder.injected
    assert (injected.kind, injected.source_ref) == ("question", "K-1")
    assert injected.lines == ["[Worker question]: K-1 (Core 1) waits on an answer: Which file?"]
    assert rig.speech_out.said == [("answer", "It is in the notes.")]


async def test_a_question_delivery_cancelled_before_it_starts_is_reported_unheard(make):
    rig = await make()
    await rig.time.advance(1.0)
    now = rig.time.now()
    notice = WorkerNotice(
        ts=now,
        task_id="K-1",
        core="Core 1",
        kind="question",
        text="Which file?",
        question_id="Q-7",
    )
    question = rig.controller._queue.from_question(notice, now)
    rig.controller._interject(question, now)
    rig.controller._runner._task.cancel()
    await rig.time.advance(1.0)
    assert rig.unpresented == ["Q-7"]
    assert rig.responder.injected == []


async def test_an_on_ask_result_is_not_proposed(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now()).model_copy(update={"deliver": "on_ask"}))
    await rig.time.advance(3.0)
    assert rig.of(ProposalResolved) == []
    assert rig.responder.injected == []
    assert rig.speech_out.said == []


@pytest.mark.parametrize("status", ("done", "waiting"))
async def test_a_worker_result_with_no_speech_stays_silent(make, status):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now(), status=status).model_copy(update={"speech": ""}))
    await rig.time.advance(2.0)
    assert rig.of(ProposalResolved) == []
    assert rig.responder.injected == []
    assert rig.speech_out.said == []


async def test_a_worker_event_of_the_reflection_goes_to_the_responder_nowhere(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now()).model_copy(update={"started_by": "reflection"}))
    await rig.time.advance(3.0)
    assert rig.responder.injected == []
    assert rig.of(ProposalResolved) == []


async def test_heartbeat_proposal_in_quiet_hours_is_refused(make):
    rig = await make(quiet=True)
    await rig.time.advance(5.0)
    outcome = await rig.controller.propose_speech(proposal("heartbeat", 1, rig.time.now()))
    await rig.time.advance(0.1)
    assert outcome == "refused"
    assert [e.outcome for e in rig.of(ProposalResolved)] == ["refused"]
    assert [outcome for _, outcome in rig.proposals.records] == ["refused"]
    assert rig.speech_out.said == []


async def test_heartbeat_proposal_after_three_idle_seconds_is_accepted(make):
    rig = await make()
    await rig.time.advance(3.0)
    outcome = await rig.controller.propose_speech(proposal("heartbeat", 1, rig.time.now()))
    await rig.time.advance(1.0)
    assert outcome == "accepted"
    assert rig.responder.injected[0].lines == ["[Context]: Mention the new page."]
    assert rig.speech_out.said == [("answer", REPLY)]
    assert rig.turns.records[-1].task_id is None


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
    rig.faces.state = human(activity="typing")
    await rig.time.advance(5.0)
    expiring = proposal("heartbeat", 1, rig.time.now()).model_copy(
        update={"expires_ts": rig.time.now() + 1.0}
    )
    assert await rig.controller.propose_speech(expiring) == "deferred"
    await rig.time.advance(1.2)
    assert [e.outcome for e in rig.of(ProposalResolved)] == ["deferred", "expired"]


async def test_conversation_ends_once_after_the_idle_timeout(make):
    rig = await make(voice=False, idle_s=5)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="hello"))
    await rig.time.advance(2.0)
    await rig.time.advance(5.0)
    await rig.time.advance(10.0)
    (ended,) = rig.of(ConversationEnded)
    assert ended.n_turns == 2
    assert {t.conversation_id for t in rig.turns.records} == {ended.conversation_id}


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


async def thinking_rig(make, cut_in: bool = False) -> Rig:
    rig = await make(cut_in=cut_in)
    rig.responder.delay_s = 6.0
    rig.responder.start_outcome = "words"
    await rig.commit()
    rig.controller._pause.answered()
    await rig.time.advance(2.0)
    assert rig.controller.state == "answer_speaking"
    assert not rig.speech_out.is_playing()
    return rig


def stop_speech(rig: Rig) -> float:
    """Publishes a speech stop now and returns its time."""
    now = rig.time.now()
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    return now


def user_texts(rig: Rig) -> list[str]:
    return [record.text for record in rig.turns.records if record.speaker == "user"]


async def test_a_wordless_short_sound_steers_nothing_and_writes_no_turn(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    await rig.time.advance(0.2)
    stop_speech(rig)
    await rig.time.advance(0.7)
    assert rig.responder.steered_with == []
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


async def test_jarvis_stop_while_the_mind_thinks_takes_the_floor_from_the_name(make):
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


async def test_three_utterances_of_two_speakers_reach_one_reply_in_order(make):
    rig = await thinking_rig(make)
    now = rig.time.now()
    rig.people.by_utterance["U-3"] = [label("Guest 1", now, now + 3.0, person_id="PG-1")]
    hold_during_reply(rig, "it is looking now", "U-2")
    hold_during_reply(rig, "what is it looking at", "U-3")
    hold_during_reply(rig, "the plan for today", "U-4")
    await advance_until(rig, lambda: len(rig.responder.calls) == 2, limit_s=10.0)
    turn = rig.responder.calls[-1]
    heard = rig.controller._runs.with_held(turn.utterance_id)
    assert [(run.display, run.text) for run in heard.runs] == [
        ("Alex", "it is looking now"),
        ("Guest 1", "what is it looking at"),
        ("Alex", "the plan for today"),
    ]
    assert user_texts(rig) == [
        QUESTION,
        "it is looking now",
        "what is it looking at",
        "the plan for today",
    ]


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


def pass_thought(rig: Rig, queued=None, level="second"):
    """Queues a thought and publishes its `ThoughtPassed`."""
    passed = (queued or thought()).model_copy(update={"level": level})
    rig.thoughts.queued[passed.thought_id] = passed
    rig.publish(ThoughtPassed(ts=rig.time.now(), thought=passed))


def fates(rig: Rig) -> list[tuple[str, str]]:
    return [(e.thought_id, e.fate) for e in rig.of(ThoughtResolved)]


async def test_a_second_thought_at_idle_rides_with_the_owner_s_next_turn(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.time.advance(1.0)
    pass_thought(rig)
    await rig.time.advance(2.0)
    assert rig.responder.injected == []
    assert rig.speech_out.said == []
    assert rig.controller.state == "idle"
    await rig.commit()
    assert rig.responder.rode[0] == [
        "[Second thought]: The paper is from 2019 (from the wiki page)."
    ]
    assert fates(rig) == [("R-1", "absorbed")]


async def test_a_second_thought_steers_the_reply_in_progress(make):
    rig = await make()
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is from 2019."]
    await rig.commit()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await rig.time.advance(3.0)
    assert rig.responder.steered_with[0].source_ref == "R-1"
    assert rig.responder.injected == []
    assert rig.speech_out.said[-1] == ("answer", "Actually, it is from 2019.")
    assert fates(rig) == [("R-1", "voiced")]
    assert rig.turns.records[-1].end_of_turn_mode == "repair"


async def test_a_second_thought_rides_with_the_owner_s_turn_and_is_absorbed(make):
    rig = await make()
    rig.responder.start_outcome = None
    await rig.time.advance(1.0)
    rig.start_speech()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await rig.commit()
    assert rig.responder.rode[0] == [
        "[Second thought]: The paper is from 2019 (from the wiki page)."
    ]
    assert rig.responder.injected == []
    assert fates(rig) == [("R-1", "absorbed")]


async def test_a_waiting_second_thought_stays_with_the_next_turn_once_the_owner_stops(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.start_speech()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await rig.time.advance(0.5)
    assert rig.responder.injected == []
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert rig.responder.injected == []
    assert rig.speech_out.said == []


async def test_a_background_thought_is_left_for_the_next_turn(make):
    rig = await make()
    await rig.time.advance(1.0)
    pass_thought(rig, level="background")
    await rig.time.advance(2.0)
    assert rig.responder.injected == []
    assert rig.thoughts.queued


async def test_a_second_thought_before_generation_steers_the_coming_answer(make):
    rig = await make()
    rig.responder.delay_s = 1.0
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is from 2019."]
    await rig.commit()
    pass_thought(rig)
    await rig.time.advance(0.3)
    assert rig.responder.injected == []
    assert rig.controller.state == "answer_speaking"
    assert rig.responder.steered_with[0].source_ref == "R-1"
    await rig.time.advance(3.0)
    assert rig.speech_out.said[-1] == ("answer", "Actually, it is from 2019.")
    assert fates(rig) == [("R-1", "voiced")]
    assert rig.turns.records[-1].end_of_turn_mode == "repair"


async def test_cut_in_stops_speech_at_a_word_and_steers_with_where_it_stopped(make):
    rig = await make(cut_in=True)
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is from 2019."]
    await rig.commit()
    await rig.time.advance(0.2)
    assert rig.speech_out.is_playing()
    rig.speech_out.progress = [
        ("One two three four five six seven eight nine ten.", 0.45),
        ("One two three four five six seven eight nine ten.", 0.6),
    ]
    pass_thought(rig)
    await advance_until(rig, lambda: rig.responder.steered_with)
    (injection,) = rig.responder.steered_with
    assert rig.speech_out.stops == 1
    assert injection.lines[0] == "[Second thought]: The paper is from 2019 (from the wiki page)."
    assert injection.lines[1].startswith("[Context]: Your speech stopped at this thought")
    assert 'after the words "One two three four five"' in injection.lines[1]


async def test_cut_in_after_generation_interjects_and_sets_said_aloud_to_what_played(make):
    rig = await make(cut_in=True)
    rig.responder.inject_reply = "Actually, it is from 2019."
    await rig.commit()
    await rig.time.advance(0.2)
    assert rig.speech_out.is_playing()
    assert not rig.responder.generating
    pass_thought(rig)
    await advance_until(rig, lambda: rig.responder.injected)
    assert rig.responder.heard_last_texts == ["One two three four five"]
    (injection,) = rig.responder.injected
    assert injection.lines[0] == "[Second thought]: The paper is from 2019 (from the wiki page)."
    assert "Your speech stopped at this thought" in injection.lines[1]


async def test_a_second_thought_between_clauses_cuts_the_speech_and_is_not_interjected_uncut(make):
    rig = await make(cut_in=True)
    rig.responder.inject_reply = "Actually, it is from 2019."
    await rig.commit()
    await rig.time.advance(0.2)
    rig.speech_out.gap = True
    assert rig.speech_out.speaking()
    assert not rig.speech_out.is_playing()
    pass_thought(rig)
    await advance_until(rig, lambda: rig.responder.injected)
    assert rig.speech_out.stops >= 1
    assert rig.responder.heard_last_texts == ["One two three four five"]
    (injection,) = rig.responder.injected
    assert "Your speech stopped at this thought" in injection.lines[1]


async def test_cut_in_off_keeps_the_sentence_boundary_steer(make):
    rig = await make()
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is from 2019."]
    await rig.commit()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await advance_until(rig, lambda: rig.responder.steered_with)
    (injection,) = rig.responder.steered_with
    assert rig.speech_out.stops == 0
    assert injection.lines == ["[Second thought]: The paper is from 2019 (from the wiki page)."]


async def test_cut_in_while_the_reply_thinks_takes_the_cut_path(make):
    rig = await thinking_rig(make, cut_in=True)
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is from 2019."]
    pass_thought(rig)
    await advance_until(rig, lambda: rig.responder.steered_with)
    (injection,) = rig.responder.steered_with
    assert injection.lines[0] == "[Second thought]: The paper is from 2019 (from the wiki page)."
    assert len(injection.lines) == 2
    assert "Your speech stopped at this thought" in injection.lines[1]
    assert rig.speech_out.stops >= 1


async def test_a_second_thought_queued_during_the_pause_steers_the_answer(make):
    rig = await make()
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is from 2019."]
    rig.responder.start_outcome = None
    await rig.speak()
    await rig.time.advance(0.5)
    assert rig.controller.state == "user_paused"
    pass_thought(rig)
    rig.responder.started[-1].mark_ready("words")
    await advance_until(rig, lambda: fates(rig) == [("R-1", "voiced")])
    assert rig.responder.steered_with[0].source_ref == "R-1"
    assert rig.speech_out.said[-1] == ("answer", "Actually, it is from 2019.")
    assert fates(rig) == [("R-1", "voiced")]


async def test_a_barge_in_during_a_steer_runs_before_the_steer_returns(make):
    rig = await make()
    rig.responder.wait_for_steer = True
    rig.responder.steer_gate = asyncio.Event()
    await rig.commit()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await rig.time.advance(0.1)
    assert rig.responder.steered_with
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.1)
    assert rig.controller.state == "idle"
    rig.responder.steer_gate.set()
    await rig.time.advance(1.0)


async def test_a_barge_in_before_the_repair_returns_the_thought(make):
    rig = await make()
    rig.responder.wait_for_steer = True
    await rig.commit()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await rig.time.advance(0.05)
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(1.0)
    assert "R-1" in rig.thoughts.queued
    assert fates(rig) == []


async def test_a_steer_that_raises_is_logged_and_leaves_the_thought_without_a_fate(make):
    rig = await thinking_rig(make)
    gate = asyncio.Event()

    async def failing_steer(injection: Injection) -> bool:
        await gate.wait()
        raise RuntimeError("the session dropped")

    rig.controller._runner.steer = failing_steer
    errors: list[str] = []
    sink = logger.add(errors.append, level="ERROR")
    pass_thought(rig)
    await settle()
    (task,) = rig.controller._tasks
    gate.set()
    await settle()
    logger.remove(sink)
    assert task.done()
    assert task.exception() is None
    assert any("R-1" in error for error in errors)
    assert fates(rig) == []
    assert "R-1" not in rig.thoughts.queued
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.1)
    assert rig.controller.state == "idle"


async def test_cut_in_while_generating_speaks_the_steered_answer_and_voices_the_thought(make):
    rig = await make(cut_in=True)
    rig.responder.wait_for_steer = True
    rig.responder.steered = ["Actually, it is from 2019."]
    await rig.commit()
    await rig.time.advance(0.2)
    assert rig.speech_out.is_playing()
    pass_thought(rig)
    await advance_until(rig, lambda: fates(rig))
    assert rig.speech_out.said[-1] == ("answer", "Actually, it is from 2019.")
    assert fates(rig) == [("R-1", "voiced")]


async def test_a_cut_in_after_generation_records_jarvis_own_cut(make):
    rig = await make(cut_in=True)
    rig.responder.inject_reply = "Actually, it is from 2019."
    await rig.commit()
    await rig.time.advance(0.2)
    assert rig.speech_out.is_playing()
    assert not rig.responder.generating
    pass_thought(rig)
    await advance_until(rig, lambda: rig.responder.injected)
    assistant = rig.turns.records[1]
    assert assistant.was_interrupted is False
    assert assistant.interrupted_clause_text is not None


async def test_a_barge_in_stays_an_interruption(make):
    rig = await make()
    await rig.commit()
    await rig.time.advance(0.43)
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))
    await rig.time.advance(0.1)
    assistant = rig.turns.records[1]
    assert assistant.was_interrupted is True


async def test_a_failed_on_ask_worker_stays_silent(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(
        worker_event(rig.time.now(), status="failed").model_copy(update={"deliver": "on_ask"})
    )
    await rig.time.advance(3.0)
    assert rig.of(ProposalResolved) == []
    assert rig.responder.injected == []
    assert rig.speech_out.said == []


async def test_a_failed_worker_of_now_is_proposed(make):
    rig = await make()
    rig.responder.inject_reply = "The research failed."
    await rig.time.advance(1.0)
    rig.publish(
        worker_event(rig.time.now(), status="failed", priority=2).model_copy(
            update={"deliver": "now"}
        )
    )
    await rig.time.advance(1.0)
    (injected,) = rig.responder.injected
    assert injected.lines == ['[Task]: failed "Find the plan": timeout']
    assert rig.speech_out.said == [("answer", "The research failed.")]


async def test_an_owner_round_result_stays_with_the_owner(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now()).model_copy(update={"by_owner": True}))
    await rig.time.advance(3.0)
    assert rig.of(ProposalResolved) == []
    assert rig.responder.injected == []
    assert rig.speech_out.said == []


async def test_an_owner_round_question_stays_in_the_worker_view(make):
    rig = await make()
    rig.responder.inject_reply = "It is in the notes."
    await rig.time.advance(1.0)
    notice = WorkerNotice(
        ts=rig.time.now(),
        task_id="K-1",
        core="Core 1",
        kind="question",
        text="Which file?",
        question_id="Q-8",
    )
    rig.publish(notice.model_copy(update={"by_owner": True}))
    await rig.time.advance(3.0)
    assert rig.of(ProposalResolved) == []
    assert rig.responder.injected == []
    rig.publish(notice.model_copy(update={"by_owner": False}))
    await rig.time.advance(1.0)
    (injected,) = rig.responder.injected
    assert (injected.kind, injected.source_ref) == ("question", "K-1")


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


async def test_speech_after_a_words_commit_and_before_its_first_audio_resumes_the_turn(make):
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
    (pause,) = rig.pauses.records
    assert pause.outcome == "committed_then_resumed"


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


async def instruction_rig(make) -> tuple[Rig, str]:
    """Returns a rig whose owner has spoken an instruction and whose reply began a tool call."""
    rig = await make()
    now = rig.time.now()
    rig.people.by_utterance["U-1"] = [label("Alex", now, now + 20.0)]
    rig.responder.voice = SilentVoice()
    rig.responder.start_outcome = "tool"
    rig.responder.reply = "<|nothing|>"
    await rig.speak(INSTRUCTION)
    await advance_until(rig, lambda: rig.controller.state == "user_thinking")
    act = rig.responder.on_acts[-1]()
    assert act is not None
    await settle()
    return rig, act


async def test_instruction_then_other_topic(make):
    rig, act = await instruction_rig(make)
    assert rig.controller.state == "user_thinking"
    assert rig.responder.calls == []
    first = rig.turns.records[0]
    assert (first.turn_id, first.text, first.end_of_turn_mode) == (act, INSTRUCTION, None)
    assert await OwnerTurn(rig.turns, rig.controller._runs).holds(act)
    rig.responder.reply = REPLY
    rig.responder.start_outcome = "words"
    await speak_on(rig, "and what is the weather like")
    await advance_until(rig, lambda: rig.responder.calls)
    await rig.time.advance(2.0)
    (turn,) = rig.responder.calls
    assert turn.text == "and what is the weather like"
    assert [t.text for t in rig.turns.records if t.speaker == "user"] == [
        INSTRUCTION,
        "and what is the weather like",
    ]
    assert rig.responder.interrupts == 0
    assert rig.speech_out.said == [("answer", REPLY)]


async def test_instruction_then_friend(make):
    rig, act = await instruction_rig(make)
    now = rig.time.now()
    rig.people.by_utterance["U-1"] = [
        label("Alex", now - 4.0, now + 0.2),
        label("Guest 1", now + 0.2, now + 6.0, person_id="PG-1"),
    ]
    rig.responder.start_outcome = "nothing"
    await speak_on(rig, "did you see the game last night", seconds=1.5)
    await rig.time.advance(DEFAULTS.turns.silent_close_s + 0.5)
    await advance_until(rig, lambda: rig.controller.state == "idle", limit_s=15.0)
    assert rig.speech_out.said == []
    assert [t.speaker for t in rig.turns.records] == ["user", "user"]
    assert rig.turns.records[0].turn_id == act
    assert rig.turns.records[1].text == "did you see the game last night"
    gate = OwnerTurn(rig.turns, rig.controller._runs)
    assert await gate.holds(act)
    assert not await gate.holds(rig.turns.records[1].turn_id)


async def test_interrupt_key_stops_mind_keeps_workers(make):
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
    assert rig.responder.injected == [] and rig.responder.steered_with == []
