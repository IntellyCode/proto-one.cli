import asyncio
from pathlib import Path

import pytest
import soundfile

from jarvis.brain.bridge_generator import BridgeGenerator
from jarvis.brain.bridge_validator import BridgeValidator
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    BridgePort,
    ConversationEnded,
    Event,
    FinalTranscript,
    PartialTranscript,
    ProposalPort,
    ProposalResolved,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    TurnStateChanged,
    UserTextSubmitted,
    VadFrame,
    WorkerEvent,
)
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.pause_audio_store import PauseAudioStore
from jarvis.turns.token_classifier import TokenClassifier
from tests.fakes import FakeClaudeGateway
from tests.turns.fakes import (
    FakeBridge,
    FakeConversationStore,
    FakeFaceSource,
    FakePauseLog,
    FakeProposalStore,
    FakeProsodyMeter,
    FakeResponder,
    FakeSmartTurn,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeTurnLog,
    VirtualClock,
    human,
    proposal,
    settle,
    tokens,
    words,
)

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
REPLY = "One two three four five six seven eight nine ten."
BRIDGE = "Right, the plan for today."
QUESTION = "what is the plan for today?"


async def voice() -> str:
    return "- I speak plainly."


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
        bridge: BridgePort | None,
    ):
        turns = DEFAULTS.turns.model_copy(update={"eot": DEFAULTS.turns.eot.model_copy(update=eot)})
        self.time = VirtualClock()
        self.bus = EventBus(asyncio.get_running_loop())
        self.events: list[Event] = []
        self.speech_in = FakeSpeechInput() if voice else None
        self.speech_out = FakeSpeechOutput(self.time)
        self.faces = FakeFaceSource(self.time, None) if voice else None
        self.responder = FakeResponder(self.time, REPLY)
        self.bridge = FakeBridge() if bridge is None else bridge
        self.smart_turn = FakeSmartTurn(0.95) if voice else None
        self.meter = FakeProsodyMeter()
        self.turns = FakeTurnLog()
        self.pauses = FakePauseLog()
        self.proposals = FakeProposalStore()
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
            DEFAULTS.bridge,
            DEFAULTS.audio.model_copy(update={"voice_barge_in": voice_barge_in}),
            DEFAULTS.heartbeat,
            self.bus,
            self.speech_in,
            self.speech_out,
            self.faces,
            self.responder,
            self.bridge if voice else None,
            self.turns,
            self.pauses,
            self.proposals,
            self.clock,
            self.smart_turn,
            FeatureExtractor(TokenClassifier(turns.eot.hold_words), self.meter),
            EndOfTurnPolicy(turns.eot, None),
            audio_store,
            lambda now: quiet,
            self.time.now,
            self.time.sleep,
        )
        subscription = self.bus.subscribe(Event)

        async def collect():
            async for event in subscription:
                self.events.append(event)

        self.tasks = [
            asyncio.create_task(collect()),
            asyncio.create_task(self.controller.run()),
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
        bridge=None,
    ) -> Rig:
        rigs.append(Rig(voice, voice_barge_in, quiet, idle_s, eot or {}, audio_store, bridge))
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
        kind="answer",
        status=status,
        effort="low",
        summary="Find the plan",
        speech="The plan is on page four." if status == "done" else None,
        detail=None,
        sources=[],
        priority=priority,
        cost_usd=None,
        error=None if status == "done" else "timeout",
    )


async def test_controller_satisfies_proposal_port(make):
    rig = await make()
    port: ProposalPort = rig.controller
    assert port.state == "idle"
    assert rig.meter.warms == 1


async def test_question_commits_at_t_min_plays_the_bridge_and_streams_the_reply(make):
    rig = await make()
    rig.bridge.ready = BRIDGE
    end = await rig.commit()
    await rig.time.advance(2.0)
    assert rig.states() == [
        "user_speaking",
        "user_paused",
        "bridge_speaking",
        "answer_speaking",
        "idle",
    ]
    assert [s.partial_text for s in rig.bridge.snapshots] == [QUESTION]
    assert sorted(rig.speech_out.said) == [("answer", REPLY), ("bridge", BRIDGE)]
    user, assistant = rig.turns.records
    assert (user.speaker, user.text, user.end_of_turn_mode) == ("user", QUESTION, "confident")
    assert rig.responder.calls == [(user, BRIDGE)]
    assert assistant.text == REPLY
    assert (assistant.bridge_source, assistant.bridge_text) == ("haiku_speculative", BRIDGE)
    assert assistant.injected_ids == ["M-1"]
    assert assistant.humour_types == ["understatement"]
    assert assistant.latency_to_first_audio_ms == pytest.approx(630, abs=1)
    assert rig.bridge.takes == [QUESTION]
    (pause,) = rig.pauses.records
    assert (pause.verdict, pause.outcome, pause.end_of_turn_mode) == (
        "commit",
        "committed",
        "confident",
    )
    assert (pause.mode, pause.rule_version, pause.audio_path) == ("normal", "eot-2", None)
    assert pause.censored
    assert pause.turn_id == user.turn_id
    assert pause.started_ts == end
    assert 0.6 <= pause.ended_ts - end < 0.7
    assert [t["action"] for t in pause.ticks] == ["wait"] * 4 + ["commit"]
    assert [t["required_ms"] for t in pause.ticks] == [600.0] * 5
    first = pause.ticks[0]
    assert first["silence_ms"] == pytest.approx(230, abs=1)
    assert (first["p_audio"], first["features"]["last_token_class"]) == (0.95, "question")
    assert first["features"]["n_words"] == 6
    assert [t["text"] for t in first["tokens"]][-2:] == [" today", "?"]
    assert rig.smart_turn.calls == 2


async def test_a_real_bridge_prefetches_from_live_partials_and_plays_at_commit(make, tmp_path):
    gateway = FakeClaudeGateway()
    result = RunResult(
        session_id="s", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False,
        result="",
    )
    line = TextDelta(text=f'{{"lane": "mind", "say": "{BRIDGE}"}}')
    gateway.script("bridge", *([line, result] for _ in range(4)))
    bridge = BridgeGenerator(
        gateway,
        DEFAULTS.bridge,
        BridgeValidator(DEFAULTS.bridge.max_words, DEFAULTS.bridge.social_max_words),
        voice,
        tmp_path / "bridge.md",
        tmp_path / "run",
        "Denis",
    )
    await bridge.start()
    rig = await make(bridge=bridge)
    start = rig.time.now()
    rig.publish(SpeechStarted(ts=start, utterance_id="U-1", onset_ts=start))
    spoken = QUESTION.split()
    for count in range(1, len(spoken) + 1):
        await rig.time.advance(0.5)
        rig.partial(" ".join(spoken[:count]), rig.time.now())
    end = rig.time.now()
    asked = len(gateway.sessions[0].prompts)
    assert asked >= 1
    rig.publish(SpeechStopped(ts=end, utterance_id="U-1", offset_ts=end))
    rig.speech_in.final = FinalTranscript(
        ts=end,
        utterance_id="U-1",
        text=QUESTION,
        raw_text=QUESTION,
        words=words(QUESTION, end),
        tokens=tokens(QUESTION, end),
        corrections=[],
        t_start=start,
        t_end=end,
        mean_confidence=None,
    )
    await rig.time.advance(3.0)
    prompts = gateway.sessions[0].prompts
    assert len(prompts) == asked + 1
    assert f'"{QUESTION}"' in prompts[-1]
    assert ("bridge", BRIDGE) in rig.speech_out.said
    _, assistant = rig.turns.records
    assert assistant.latency_to_first_audio_ms < 750


async def test_the_latest_partial_is_prefetched_again_when_the_pause_opens(make):
    rig = await make()
    start = rig.time.now()
    rig.publish(SpeechStarted(ts=start, utterance_id="U-1", onset_ts=start))
    await rig.time.advance(0.5)
    rig.partial("what is the plan", rig.time.now())
    await rig.time.advance(0.5)
    rig.partial(QUESTION, rig.time.now())
    end = rig.time.now()
    rig.publish(SpeechStopped(ts=end, utterance_id="U-1", offset_ts=end))
    await rig.time.advance(0.3)
    assert [s.partial_text for s in rig.bridge.snapshots] == ["what is the plan", QUESTION]


async def test_end_without_playback_in_the_window_is_stored_uncensored(make):
    rig = await make()
    rig.responder.delay_s = 1.6
    await rig.commit()
    await rig.time.advance(1.0)
    assert rig.pauses.records == []
    await rig.time.advance(0.8)
    (pause,) = rig.pauses.records
    assert (pause.outcome, pause.censored) == ("committed", False)


async def test_speech_after_the_window_before_the_answer_records_a_false_commit(make):
    rig = await make()
    rig.responder.delay_s = 5.0
    await rig.commit()
    await rig.time.advance(1.7)
    assert rig.pauses.records == []
    rig.start_speech()
    await rig.time.advance(1.0)
    (pause,) = rig.pauses.records
    assert (pause.outcome, pause.censored) == ("committed_then_resumed", False)
    assert rig.controller.state == "user_speaking"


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
    rig.smart_turn.p = 0.96
    await rig.speak("I would like to know the answers and")
    await rig.time.advance(1.0)
    assert rig.controller.state == "user_thinking"
    await rig.controller.drop_utterance()
    await rig.time.advance(3.0)
    assert rig.states() == ["user_speaking", "user_paused", "user_thinking", "idle"]
    assert rig.turns.records == [] and rig.pauses.records == []
    assert rig.speech_out.said == []


async def test_trailing_conjunction_holds_to_t_hold_and_commits_as_hold_expired(make):
    rig = await make()
    rig.smart_turn.p = 0.96
    end = await rig.speak("I would like to know the answers and")
    await rig.time.advance(2.9)
    assert rig.controller.state == "user_thinking"
    view = rig.controller.view
    assert (view.state, view.hold_reason) == ("user_thinking", "conjunction")
    assert view.held_since_ts == pytest.approx(end + 0.23, abs=0.001)
    assert view.p_end == pytest.approx(1 / (1 + 2.718281828 ** -(-6.0 + 8.0 * 0.96)))
    await rig.time.advance(0.2)
    assert rig.states()[:4] == ["user_speaking", "user_paused", "user_thinking", "bridge_speaking"]
    assert rig.turns.records[0].end_of_turn_mode == "hold_expired"
    await rig.time.advance(1.6)
    (pause,) = rig.pauses.records
    assert pause.end_of_turn_mode == "hold_expired"
    assert 3.0 <= pause.ended_ts - end < 3.1
    assert [t["state"] for t in pause.ticks][:2] == ["user_paused", "user_thinking"]
    assert {t["hold_reason"] for t in pause.ticks} == {"conjunction"}


async def test_trailing_filler_holds(make):
    rig = await make()
    rig.smart_turn.p = 0.006
    await rig.speak("the real question is, um")
    await rig.time.advance(2.5)
    view = rig.controller.view
    assert (view.state, view.hold_reason) == ("user_thinking", "filler")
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
    assert pause.ticks[-1]["tokens"][-1]["text"] == "."


async def test_speech_300_ms_after_a_commit_during_the_bridge_stops_it_and_marks_the_pause(make):
    rig = await make()
    rig.bridge.ready = BRIDGE
    rig.responder.delay_s = 3.0
    await rig.commit()
    await rig.time.advance(0.23)
    assert rig.controller.state == "bridge_speaking"
    commit_ts = rig.of(TurnStateChanged)[2].ts
    rig.start_speech()
    resume_ts = rig.time.now()
    await rig.time.advance(0.05)
    assert resume_ts - commit_ts == pytest.approx(0.3, abs=0.001)
    assert rig.controller.state == "user_speaking"
    assert rig.speech_out.stops == 1
    assert rig.responder.interrupts == 1
    assert rig.bridge.cancels == 1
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
    assert assistant.text == "One two three four five"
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
    rig.publish(PartialTranscript(ts=now, utterance_id="U-2", text="no wait stop", words=[]))
    for i in range(17):
        rig.publish(VadFrame(ts=now + i * 0.032, prob=0.9, rms=0.1, muted=False))
    await rig.time.advance(0.05)
    assert rig.controller.state == "user_speaking"
    assert rig.states()[-2:] == ["answer_speaking", "user_speaking"]
    assert rig.speech_in.muted == []
    assert rig.turns.records[-1].was_interrupted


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


async def test_worker_result_waits_for_idle_and_is_spoken_verbatim(make):
    rig = await make()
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
    assert proactive.humour_types == []
    assert rig.states()[-2:] == ["interjecting", "idle"]
    assert [outcome for _, outcome in rig.proposals.records] == ["deferred"]
    rig.publish(worker_event(rig.time.now()))
    await rig.time.advance(1.5)
    assert rig.of(ProposalResolved)[-1].outcome == "refused"


async def test_worker_failure_is_phrased_by_the_responder(make):
    rig = await make()
    await rig.time.advance(1.0)
    rig.publish(worker_event(rig.time.now(), status="failed", priority=2))
    await rig.time.advance(1.0)
    (delivered,) = rig.responder.delivered
    assert delivered.instruction == 'Your research on "Find the plan" failed: timeout'
    assert rig.speech_out.said == [("answer", f"Phrased: {delivered.instruction}")]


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
    assert rig.speech_out.said == [("answer", "Phrased: Mention the new page.")]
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
    await rig.controller.submit_text("hello")
    await rig.time.advance(2.0)
    await rig.time.advance(5.0)
    await rig.time.advance(10.0)
    (ended,) = rig.of(ConversationEnded)
    assert ended.n_turns == 2
    assert {t.conversation_id for t in rig.turns.records} == {ended.conversation_id}


async def test_typed_text_turn_runs_without_a_bridge(make):
    rig = await make(voice=False)
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="hello there"))
    await rig.time.advance(2.0)
    user, assistant = rig.turns.records
    assert (user.channel, user.end_of_turn_mode, user.text) == ("text", "text", "hello there")
    assert rig.responder.calls == [(user, None)]
    assert (assistant.channel, assistant.bridge_source) == ("text", "none")
    assert assistant.humour_types == ["understatement"]
    assert rig.speech_out.said == [("answer", REPLY)]
    assert rig.bridge.takes == []
    assert rig.states() == ["answer_speaking", "idle"]


async def thinking_rig(make) -> Rig:
    rig = await make()
    rig.responder.delay_s = 6.0
    await rig.commit()
    await rig.time.advance(2.0)
    assert rig.controller.state == "answer_speaking"
    assert not rig.speech_out.is_playing()
    return rig


async def test_a_backchannel_while_the_mind_thinks_leaves_the_reply_running(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    rig.partial("Mm-hmm.", rig.time.now() + 0.3)
    await rig.time.advance(0.3)
    now = rig.time.now()
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    await rig.time.advance(0.7)
    assert rig.controller.state == "answer_speaking"
    assert rig.responder.interrupts == 0
    assert rig.speech_in.abandons == 1
    await rig.time.advance(6.0)
    assert rig.speech_out.said == [("answer", REPLY)]
    assert not rig.turns.records[-1].was_interrupted


async def test_a_wordless_short_sound_while_the_mind_thinks_is_a_backchannel(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    await rig.time.advance(0.2)
    now = rig.time.now()
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    await rig.time.advance(0.7)
    assert rig.controller.state == "answer_speaking"
    assert rig.responder.interrupts == 0


async def test_a_word_outside_the_backchannels_barges_in_from_the_onset(make):
    rig = await thinking_rig(make)
    onset = rig.time.now()
    rig.start_speech()
    rig.partial("wait", onset + 0.2)
    await rig.time.advance(0.15)
    assert rig.controller.state == "user_speaking"
    assert rig.responder.interrupts == 1
    assert rig.speech_in.abandons == 0
    assert rig.controller._utterance._start_ts == onset


async def test_speech_running_past_backchannel_ms_barges_in(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    rig.partial("yeah", rig.time.now() + 0.3)
    await rig.time.advance(0.7)
    assert rig.controller.state == "answer_speaking"
    await rig.time.advance(0.2)
    assert rig.controller.state == "user_speaking"
    assert rig.responder.interrupts == 1


async def test_speech_stopped_before_its_verdict_opens_its_pause_after_the_barge_in(make):
    rig = await thinking_rig(make)
    rig.start_speech()
    await rig.time.advance(0.3)
    stop = rig.time.now()
    rig.publish(SpeechStopped(ts=stop, utterance_id="U-2", offset_ts=stop))
    await rig.time.advance(0.1)
    assert rig.controller.state == "answer_speaking"
    rig.partial("stop", stop)
    await rig.time.advance(0.1)
    assert rig.responder.interrupts == 1
    await rig.time.advance(0.2)
    assert rig.controller.state in ("user_paused", "user_thinking")
