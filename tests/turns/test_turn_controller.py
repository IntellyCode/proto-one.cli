import asyncio
from pathlib import Path

import pytest
import soundfile
from loguru import logger

from jarvis.audio.name_gate import NameGate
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
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    ThoughtPassed,
    ThoughtResolved,
    TurnStateChanged,
    TypedMode,
    UserTextSubmitted,
    VadFrame,
    WorkerEvent,
    WorkerNotice,
)
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.pause_audio_store import PauseAudioStore
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.owner import owner
from tests.turns.fakes import (
    FakeConversationStore,
    FakeFaceSource,
    FakePauseLog,
    FakePeople,
    FakeProposalStore,
    FakeProsodyMeter,
    FakeResponder,
    FakeSmartTurn,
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
    thought,
    tokens,
    words,
)
from tests.turns.samples import WORKED_EOT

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
        voice_barge_in: bool,
        quiet: bool,
        idle_s: int,
        eot: dict[str, object],
        audio_store: PauseAudioStore | None,
        cut_in: bool = False,
        echo_cancel: bool = False,
    ):
        worked = DEFAULTS.turns.eot.model_copy(update=WORKED_EOT | eot)
        turns = DEFAULTS.turns.model_copy(update={"eot": worked})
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
        self.smart_turn = FakeSmartTurn(0.95) if voice else None
        self.meter = FakeProsodyMeter()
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
        self.controller = TurnController(
            turns,
            DEFAULTS.audio.model_copy(
                update={"voice_barge_in": voice_barge_in, "echo_cancel": echo_cancel}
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
            self.turns,
            self.pauses,
            self.proposals,
            self.clock,
            self.smart_turn,
            FeatureExtractor(self.meter),
            EndOfTurnPolicy(turns.eot, None),
            audio_store,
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
        voice_barge_in=False,
        quiet=False,
        idle_s=600,
        eot=None,
        audio_store=None,
        cut_in=False,
        echo_cancel=False,
    ) -> Rig:
        rigs.append(
            Rig(
                voice,
                voice_barge_in,
                quiet,
                idle_s,
                eot or {},
                audio_store,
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
    assert rig.meter.warms == 1


async def test_question_commits_at_t_min_and_streams_the_reply(make):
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
    assert rig.responder.calls == [user]
    assert assistant.text == REPLY
    assert (assistant.bridge_source, assistant.bridge_text) == ("none", None)
    assert assistant.injected_ids == ["M-1"]
    assert assistant.humour_types == ["understatement"]
    assert assistant.latency_to_first_audio_ms == pytest.approx(630, abs=1)
    (pause,) = rig.pauses.records
    assert (pause.verdict, pause.outcome, pause.end_of_turn_mode) == (
        "commit",
        "committed",
        "confident",
    )
    assert (pause.mode, pause.rule_version, pause.audio_path) == ("normal", "eot-4", None)
    assert pause.censored
    assert pause.turn_id == user.turn_id
    assert pause.started_ts == end
    assert 0.6 <= pause.ended_ts - end < 0.7
    assert [t["action"] for t in pause.ticks] == ["wait"] * 4 + ["commit"]
    assert [t["required_ms"] for t in pause.ticks] == [600.0] * 5
    first = pause.ticks[0]
    assert first["silence_ms"] == pytest.approx(230, abs=1)
    assert (first["p_audio"], first["features"]["closing_mark"]) == (0.95, "question")
    assert first["features"]["n_words"] == 6
    assert [t["text"] for t in first["tokens"]][-2:] == [" today", "?"]
    assert rig.smart_turn.calls == 2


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


async def test_an_end_after_the_first_sample_in_the_window_is_stored_censored(make):
    rig = await make()
    await rig.commit()
    await advance_until(rig, lambda: rig.speech_out.audio_started())
    await rig.time.advance(2.0)
    (pause,) = rig.pauses.records
    assert (pause.outcome, pause.censored) == ("committed", True)


async def test_speech_after_the_window_before_the_answer_leaves_the_reply_running(make):
    rig = await make()
    rig.responder.delay_s = 5.0
    await rig.commit()
    await rig.time.advance(1.7)
    assert rig.pauses.records == []
    rig.start_speech()
    await rig.time.advance(1.0)
    assert rig.pauses.records == []
    assert rig.controller.state == "answer_speaking"
    assert rig.responder.interrupts == 0


async def test_playback_200_ms_after_the_commit_censors_the_pause(make):
    rig = await make()
    rig.responder.delay_s = 0.2
    await rig.commit()
    await rig.time.advance(1.6)
    (pause,) = rig.pauses.records
    assert (pause.outcome, pause.censored) == ("committed", True)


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
    rig.smart_turn.p = 0.2
    await rig.speak("I would like to know the answers")
    await rig.time.advance(1.0)
    assert rig.controller.state == "user_thinking"
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert rig.states() == ["user_speaking", "user_paused", "user_thinking", "idle"]
    assert rig.turns.records == [] and rig.pauses.records == []
    assert rig.speech_out.said == []


async def test_low_p_end_holds_to_t_max_and_commits_as_hold_expired(make):
    rig = await make()
    rig.smart_turn.p = 0.2
    end = await rig.speak("I would like to know the answers")
    await rig.time.advance(2.4)
    assert rig.controller.state == "user_thinking"
    view = rig.controller.view
    assert (view.state, view.hold_reason) == ("user_thinking", "low_p_end")
    assert view.held_since_ts == pytest.approx(end + 0.23, abs=0.001)
    assert view.p_end == pytest.approx(1 / (1 + 2.718281828 ** -(-6.0 + 8.0 * 0.2)))
    await rig.time.advance(0.2)
    assert rig.states()[:4] == ["user_speaking", "user_paused", "user_thinking", "answer_speaking"]
    assert rig.turns.records[0].end_of_turn_mode == "hold_expired"
    await rig.time.advance(1.6)
    (pause,) = rig.pauses.records
    assert pause.end_of_turn_mode == "hold_expired"
    assert 2.5 <= pause.ended_ts - end < 2.6
    assert [t["state"] for t in pause.ticks][:2] == ["user_paused", "user_thinking"]
    assert {t["hold_reason"] for t in pause.ticks} == {"low_p_end"}


async def test_a_low_smart_turn_score_holds(make):
    rig = await make()
    rig.smart_turn.p = 0.006
    await rig.speak("the real question is, um")
    await rig.time.advance(2.4)
    view = rig.controller.view
    assert (view.state, view.hold_reason) == ("user_thinking", "low_p_end")
    assert view.p_end < DEFAULTS.turns.eot.lo
    assert rig.turns.records == []


async def test_short_greeting_waits_and_a_resume_at_540_ms_keeps_the_turn_open(make):
    rig = await make()
    rig.smart_turn.p = 0.96
    end = await rig.speak("Hi there.")
    await rig.time.advance(0.54)
    assert rig.controller.state == "user_paused"
    rig.start_speech()
    await rig.time.advance(0.1)
    assert rig.controller.state == "user_speaking"
    (pause,) = rig.pauses.records
    assert (pause.verdict, pause.outcome, pause.turn_id) == ("resume", "user_resumed", None)
    assert pause.ended_ts - end == pytest.approx(0.54, abs=0.001)
    assert {t["required_ms"] for t in pause.ticks} == {900.0}
    assert {t["action"] for t in pause.ticks} == {"wait"}
    assert rig.turns.records == []
    assert rig.speech_out.said == []


async def test_a_late_partial_leaves_the_silence_clock_monotonic(make):
    rig = await make()
    rig.smart_turn.p = 0.5
    end = await rig.speak("so the first thing")
    await rig.time.advance(0.35)
    rig.partial("so the first thing is.", end + 0.4, punctuation_lag_s=0.3)
    await rig.time.advance(0.5)
    rig.start_speech()
    await rig.time.advance(0.05)
    (pause,) = rig.pauses.records
    silences = [t["silence_ms"] for t in pause.ticks]
    assert silences[0] == pytest.approx(230, abs=1)
    steps = [b - a for a, b in zip(silences, silences[1:], strict=False)]
    assert steps == pytest.approx([100.0] * len(steps), abs=1)
    assert pause.ticks[0]["tokens"][-1]["text"] == "."


async def test_speech_300_ms_after_a_commit_stops_it_and_marks_the_pause(make):
    rig = await make()
    await rig.commit()
    await rig.time.advance(0.23)
    assert rig.controller.state == "answer_speaking"
    commit_ts = rig.of(TurnStateChanged)[2].ts
    rig.start_speech()
    resume_ts = rig.time.now()
    await rig.time.advance(0.05)
    assert resume_ts - commit_ts == pytest.approx(0.3, abs=0.001)
    assert rig.controller.state == "user_speaking"
    assert rig.speech_out.stops == 1
    assert rig.responder.interrupts == 1
    (pause,) = rig.pauses.records
    assert (pause.outcome, pause.ended_ts, pause.censored) == (
        "committed_then_resumed",
        resume_ts,
        True,
    )
    assert rig.turns.records[0].speaker == "user"
    assert all(t.speaker == "user" or t.was_interrupted for t in rig.turns.records)


async def test_speech_within_the_window_after_the_reply_ended_is_a_resume(make):
    rig = await make()
    rig.responder.reply = "Sure."
    await rig.commit()
    await rig.time.advance(0.4)
    assert rig.controller.state == "idle"
    rig.start_speech()
    await rig.time.advance(0.05)
    assert rig.controller.state == "user_speaking"
    assert rig.responder.interrupts == 1
    assert rig.pauses.records[0].outcome == "committed_then_resumed"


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


async def test_patient_mode_commits_at_patient_commit_ms_and_stores_the_audio(make, tmp_path):
    store = PauseAudioStore(tmp_path, 10)
    rig = await make(eot={"mode": "patient", "store_audio": False}, audio_store=store)
    end = await rig.speak()
    await rig.time.advance(2.9)
    assert rig.controller.state == "user_paused"
    await rig.time.advance(0.2)
    assert rig.turns.records[0].end_of_turn_mode == "late_commit"
    await rig.time.advance(1.6)
    await until(lambda: rig.pauses.records)
    (pause,) = rig.pauses.records
    assert (pause.end_of_turn_mode, pause.mode) == ("late_commit", "patient")
    assert 3.0 <= pause.ended_ts - end < 3.1
    assert {t["required_ms"] for t in pause.ticks} == {600.0}
    samples, rate = soundfile.read(pause.audio_path)
    assert (len(samples), rate) == (8 * 16_000, 16_000)


async def test_store_audio_saves_resumed_pauses(make, tmp_path):
    rig = await make(audio_store=PauseAudioStore(tmp_path, 10))
    await rig.speak("so the first thing")
    await rig.time.advance(0.3)
    rig.start_speech()
    await rig.time.advance(0.05)
    await until(lambda: rig.pauses.records)
    (pause,) = rig.pauses.records
    assert pause.audio_path == str(tmp_path / f"{pause.pause_id}.flac")


async def test_feature_audio_ends_at_the_vad_stop(make):
    rig = await make()
    await rig.speak()
    await rig.time.advance(0.25)
    assert rig.meter.lengths == [8 * 16_000 - round(0.23 * 16_000)]


async def test_resume_from_paused_and_from_thinking_writes_resumed_pauses(make):
    rig = await make()
    rig.smart_turn.p = 0.9
    await rig.speak("what is the plan for today")
    await rig.time.advance(0.3)
    assert rig.controller.state == "user_paused"
    rig.smart_turn.p = 0.2
    await rig.speak()
    await rig.time.advance(0.3)
    assert rig.controller.state == "user_thinking"
    assert rig.controller.view.hold_reason == "low_p_end"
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
    assert rig.controller.view.hold_reason is None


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


async def test_voice_barge_in_after_the_window_enters_user_speaking(make):
    rig = await make(voice_barge_in=True)
    rig.responder.reply = " ".join(["word"] * 40)
    await rig.commit()
    await rig.time.advance(2.0)
    assert rig.speech_in.barge_in_mode == [True]
    assert rig.pauses.records[0].outcome == "committed"
    now = rig.time.now()
    rig.start_speech()
    rig.publish(
        PartialTranscript(
            ts=now, utterance_id="U-2", text="no wait stop", raw_text="no wait stop", words=[]
        )
    )
    for i in range(17):
        rig.publish(VadFrame(ts=now + i * 0.032, prob=0.9, rms=0.1, muted=False))
    await rig.time.advance(0.05)
    assert rig.controller.state == "user_speaking"
    assert rig.states()[-2:] == ["answer_speaking", "user_speaking"]
    assert rig.speech_in.muted == []
    assert rig.turns.records[-1].was_interrupted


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


async def test_a_name_while_the_reply_plays_cuts_it_and_opens_the_utterance(make):
    rig = await make(echo_cancel=True)
    rig.responder.reply = " ".join(["word"] * 40)
    await rig.commit()
    await rig.time.advance(2.0)
    assert rig.controller.state == "answer_speaking"
    assert rig.speech_out.is_playing()
    start = rig.time.now() - 0.4
    rig.publish(SpeechStarted(ts=start, utterance_id="U-2", onset_ts=start))
    await rig.time.advance(0.1)
    stop = rig.time.now()
    rig.publish(SpeechStopped(ts=stop, utterance_id="U-2", offset_ts=stop))
    await rig.time.advance(0.1)
    rig.publish(name_heard(rig.time.now(), start))
    await rig.time.advance(0.1)
    assert rig.controller.state == "user_speaking"
    assert rig.states()[-2:] == ["answer_speaking", "user_speaking"]
    assert rig.controller._utterance._start_ts == start
    assert rig.controller._utterance._vad_stop_ts == stop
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
    await rig.time.advance(end + 1.55 - rig.time.now())
    assert rig.speech_out.is_playing()
    await rig.time.advance(0.15)
    assert not rig.speech_out.is_playing()
    assert rig.speech_in.muted == [True]
    await rig.time.advance(0.4)
    assert rig.speech_in.muted == [True, False]


async def test_worker_result_waits_for_idle_and_is_told_by_the_responder(make):
    rig = await make()
    rig.responder.inject_reply = "The plan is on page four."
    await rig.commit()
    await rig.time.advance(0.2)
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(1.0)
    assert rig.controller.state == "idle"
    idle_ts = rig.of(TurnStateChanged)[-1].ts
    await rig.time.advance(1.5)
    outcomes = [(e.outcome, e.source_ref) for e in rig.of(ProposalResolved)]
    assert outcomes == [("deferred", "K-1"), ("accepted", "K-1"), ("delivered", "K-1")]
    accepted = rig.of(ProposalResolved)[1]
    assert 1.0 <= accepted.ts - idle_ts < 1.1
    assert rig.speech_out.said[-1] == ("answer", "The plan is on page four.")
    proactive = rig.turns.records[-1]
    assert (proactive.end_of_turn_mode, proactive.task_id) == ("proactive", "K-1")
    assert proactive.humour_types == ["understatement"]
    assert rig.states()[-2:] == ["interjecting", "idle"]
    assert [outcome for _, outcome in rig.proposals.records] == ["deferred"]
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(1.5)
    assert rig.of(ProposalResolved)[-1].outcome == "refused"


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
    await rig.commit()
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


async def say_during_reply(rig: Rig, text: str, utterance_id: str, seconds: float = 0.3):
    """Says `text` for `seconds` while the reply runs and waits for the guard's verdict."""
    start = rig.time.now()
    rig.start_speech()
    await rig.time.advance(seconds)
    end = rig.time.now()
    rig.partial(text, end)
    rig.speech_in.final = final(text, utterance_id, start, end)
    stop_speech(rig)
    await rig.time.advance(0.7)


async def test_a_passing_mention_while_the_mind_thinks_waits_for_the_completed_answer(make):
    rig = await thinking_rig(make)
    await say_during_reply(rig, "you know how cool Jarvis is", "U-2", seconds=1.5)
    assert rig.controller.state == "answer_speaking"
    assert rig.responder.interrupts == 0
    await advance_until(rig, lambda: len(rig.responder.calls) == 2, limit_s=10.0)
    first, second = rig.responder.calls
    assert second.text == "you know how cool Jarvis is"
    assert second.end_of_turn_mode is None
    replies = [record for record in rig.turns.records if record.speaker == "assistant"]
    assert not replies[0].was_interrupted
    assert user_texts(rig) == [QUESTION, "you know how cool Jarvis is"]


async def test_jarvis_stop_while_the_mind_thinks_cuts_the_reply_from_the_name(make):
    rig = await thinking_rig(make)
    onset = rig.time.now()
    rig.start_speech()
    await rig.time.advance(0.4)
    rig.partial("Jarvis, stop.", rig.time.now())
    await settle()
    assert rig.responder.interrupts == 1
    assert rig.controller.state == "user_speaking"
    assert rig.controller._utterance._start_ts == pytest.approx(onset)
    await rig.time.advance(0.1)
    assert [record.speaker for record in rig.turns.records] == ["user"]


async def test_two_held_utterances_reach_one_reply(make):
    rig = await thinking_rig(make)
    await say_during_reply(rig, "okay so it looks at that now", "U-2")
    await say_during_reply(rig, "and then we eat", "U-3")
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
    await say_during_reply(rig, "it is looking now", "U-2")
    await say_during_reply(rig, "what is it looking at", "U-3")
    await say_during_reply(rig, "the plan for today", "U-4")
    await advance_until(rig, lambda: len(rig.responder.calls) == 2, limit_s=10.0)
    turn = rig.responder.calls[-1]
    heard = rig.controller._runs.with_held(turn.utterance_id)
    assert [(run.display, run.text) for run in heard.runs] == [
        ("Denis", "it is looking now"),
        ("Guest 1", "what is it looking at"),
        ("Denis", "the plan for today"),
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
    await say_during_reply(rig, "it is looking now", "U-2")
    await rig.time.advance(8.0)
    assert user_texts(rig) == [QUESTION, "it is looking now"]
    rig.muted = False
    await rig.time.advance(2.0)
    assert len(rig.responder.calls) == 1


async def test_a_key_stop_writes_the_held_speech_and_starts_no_query(make):
    rig = await thinking_rig(make)
    await say_during_reply(rig, "it is looking now", "U-2")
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


async def test_the_duplex_reads_the_raw_words_and_the_guard_the_corrected_text(make):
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
    assert rig.controller._duplex._partial_words == raw.split()
    assert rig.controller._guard.heard == corrected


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


async def test_a_second_thought_at_idle_is_injected_and_its_repair_is_written(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.responder.inject_reply = "Actually, it is from 2019."
    pass_thought(rig)
    await rig.time.advance(1.0)
    (injected,) = rig.responder.injected
    assert injected.kind == "second_thought"
    assert injected.lines == ["[Second thought]: The paper is from 2019 (from the wiki page)."]
    assert rig.speech_out.said == [("answer", "Actually, it is from 2019.")]
    repair = rig.turns.records[-1]
    assert (repair.end_of_turn_mode, repair.text) == ("repair", "Actually, it is from 2019.")
    assert fates(rig) == [("R-1", "voiced")]
    assert rig.controller.state == "idle"


async def test_a_second_thought_answered_with_nothing_is_declined_and_writes_no_turn(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.responder.inject_reply = ""
    pass_thought(rig)
    await rig.time.advance(1.0)
    assert rig.turns.records == []
    assert fates(rig) == [("R-1", "declined")]
    assert rig.controller.state == "idle"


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


async def test_a_second_thought_waits_while_the_owner_speaks_and_rides_with_his_turn(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.start_speech()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await rig.time.advance(1.0)
    assert rig.responder.injected == []
    assert "R-1" in rig.thoughts.queued
    rig.thoughts.take("C-1")
    await rig.controller.drop_utterance()
    await rig.time.advance(1.0)
    assert rig.responder.injected == []
    assert fates(rig) == []


async def test_a_waiting_second_thought_is_delivered_once_the_owner_stops(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.start_speech()
    await rig.time.advance(0.2)
    pass_thought(rig)
    await rig.time.advance(0.5)
    assert rig.responder.injected == []
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert len(rig.responder.injected) == 1
    assert fates(rig) == [("R-1", "voiced")]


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
    await rig.speak()
    await rig.time.advance(0.3)
    assert rig.controller.state == "user_paused"
    pass_thought(rig)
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
