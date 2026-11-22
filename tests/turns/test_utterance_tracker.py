import asyncio
from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import FinalTranscript, TurnProvisional, TurnWithdrawn
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_state_machine import TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker
from tests.fakes.owner import owner
from tests.turns.fakes import (
    FakePeople,
    FakeReply,
    FakeSpeechInput,
    RecordingBus,
    spoken,
    tokens,
    words,
)

TURNS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns
NOW = 1_000_000.0


class Pause:
    """Pause recorder that records each opened and closed pause and the answers begun."""

    def __init__(self):
        self.opened: list[float] = []
        self.closed: list[tuple[object, ...]] = []
        self.answers = 0

    def open(self, started_ts: float):
        """Records `started_ts`."""
        self.opened.append(started_ts)

    async def close(self, *args: object):
        """Records the call."""
        self.closed.append(args)

    def answered(self):
        """Counts the call."""
        self.answers += 1


class Commits:
    """Commit sequence recording each commit with its VAD stop and transcript text."""

    def __init__(self):
        self.commits: list[tuple[str, float, float | None, str]] = []

    async def commit(
        self, mode: str, now: float, speech_end_ts: float | None, final: FinalTranscript
    ):
        """Records the commit."""
        self.commits.append((mode, now, speech_end_ts, final.text))


class Responder:
    """Responder recording each started reply and the withdrawals."""

    def __init__(self):
        self.started: list[tuple[str, float, FakeReply]] = []
        self.withdrawn = 0

    def anticipate(self, heard, audio_end_ts: float) -> FakeReply:
        """Records the start and returns a reply that waits for the test."""
        reply = FakeReply()
        self.started.append((spoken(heard), audio_end_ts, reply))
        return reply

    def withdraw(self):
        """Counts the call."""
        self.withdrawn += 1


def final(text: str, end: float) -> FinalTranscript:
    return FinalTranscript(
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


Parts = tuple[UtteranceTracker, TurnStateMachine, Pause, Commits, Responder, FakeSpeechInput]
BUS = RecordingBus()


def tracker() -> Parts:
    machine = TurnStateMachine(RecordingBus(), NOW, lambda: None)
    pause, commits, responder = Pause(), Commits(), Responder()
    speech_in = FakeSpeechInput()
    utterance = UtteranceTracker(
        TURNS,
        machine,
        pause,
        commits,
        responder,
        SpeakerRuns(FakePeople(), owner()),
        speech_in,
        task_started=lambda: None,
        bus=BUS,
        now=lambda: NOW,
    )
    BUS.events.clear()
    return utterance, machine, pause, commits, responder, speech_in


async def paused(text: str = "what is the plan") -> Parts:
    utterance, machine, pause, commits, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
    utterance.stopped(NOW + 1.0)
    speech_in.final = final(text, NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    return utterance, machine, pause, commits, responder, speech_in


async def test_the_pause_opens_after_the_start_silence_and_starts_the_reply_on_the_transcript():
    utterance, machine, pause, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
    utterance.stopped(NOW + 1.0)
    speech_in.final = final("what is the plan", NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s - 0.05)
    assert machine.state == "user_speaking"
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert machine.state == "user_paused"
    assert pause.opened == [NOW + 1.0]
    assert [(text, end) for text, end, _ in responder.started] == [
        ("what is the plan", NOW + 1.0)
    ]


async def test_a_ready_reply_commits_on_the_transcript_it_started_on():
    utterance, machine, pause, commits, responder, _ = await paused()
    now = NOW + 1.5
    await utterance.advance(now)
    assert commits.commits == []
    responder.started[-1][2].mark_ready("words")
    await utterance.advance(now)
    assert commits.commits == [("confident", now, NOW + 1.0, "what is the plan")]
    assert pause.answers == 0


async def test_a_tool_reply_begins_its_answer_at_the_commit():
    utterance, _, pause, commits, responder, _ = await paused()
    responder.started[-1][2].mark_ready("tool")
    await utterance.advance(NOW + 1.5)
    assert len(commits.commits) == 1
    assert pause.answers == 1


async def test_a_reply_of_nothing_holds_the_utterance_open_until_the_silent_close():
    utterance, machine, pause, commits, responder, _ = await paused()
    responder.started[-1][2].mark_ready("nothing")
    await utterance.advance(NOW + 1.5)
    assert machine.state == "user_thinking"
    assert commits.commits == []
    await utterance.advance(NOW + 1.0 + TURNS.silent_close_s)
    assert len(commits.commits) == 1
    assert pause.answers == 1


async def test_speech_in_a_pause_withdraws_the_reply_and_closes_the_pause_as_resumed():
    utterance, machine, pause, commits, responder, _ = await paused()
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    assert machine.state == "user_speaking"
    assert responder.withdrawn == 1
    assert pause.closed == [(NOW + 1.6, "resume", None, None, "user_resumed")]
    responder.started[-1][2].mark_ready("words")
    await utterance.advance(NOW + 1.7)
    assert commits.commits == []


async def test_a_pause_with_no_words_starts_nothing_and_drops_at_the_silent_close():
    utterance, machine, _, commits, responder, speech_in = await paused("")
    assert responder.started == []
    await utterance.advance(NOW + 1.0 + TURNS.silent_close_s)
    assert machine.state == "idle"
    assert speech_in.abandons == 1
    assert commits.commits == []


async def test_the_transcript_starts_at_the_stop_and_the_pause_takes_it():
    utterance, _, _, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
    speech_in.final = final("what is the plan", NOW + 1.0)
    utterance.stopped(NOW + 1.0)
    await asyncio.sleep(0)
    assert speech_in.transcripts == 0
    utterance.start_transcript(NOW + 1.0)
    await asyncio.sleep(0)
    assert speech_in.transcripts == 1
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert speech_in.transcripts == 1
    assert [text for text, _, _ in responder.started] == ["what is the plan"]


async def test_a_resume_before_the_start_silence_discards_the_transcript():
    utterance, machine, _, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
    speech_in.final = final("what is", NOW + 1.0)
    utterance.stopped(NOW + 1.0)
    utterance.start_transcript(NOW + 1.0)
    await asyncio.sleep(0)
    await utterance.speech_started(NOW + 1.2, NOW + 1.2)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert machine.state == "user_speaking"
    assert responder.started == []
    speech_in.final = final("what is the plan", NOW + 2.0)
    utterance.stopped(NOW + 2.0)
    await utterance.open_pause(NOW + 2.0 + TURNS.start_silence_s)
    assert [text for text, _, _ in responder.started] == ["what is the plan"]


async def test_a_failed_transcript_task_falls_back_to_a_fresh_read():
    utterance, _, _, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
    reads = iter([RuntimeError("batch pass failed"), final("what is the plan", NOW + 1.0)])

    async def transcript() -> FinalTranscript:
        result = next(reads)
        if isinstance(result, Exception):
            raise result
        return result

    speech_in.transcript = transcript
    utterance.stopped(NOW + 1.0)
    utterance.start_transcript(NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert [text for text, _, _ in responder.started] == ["what is the plan"]


async def test_the_reply_start_announces_the_provisional_turn_and_a_resume_withdraws_it():
    utterance, _, _, _, _, _ = await paused("what is the plan")
    (provisional,) = BUS.of(TurnProvisional)
    assert provisional.text == "what is the plan"
    await utterance.speech_started(NOW + 3.0, NOW + 3.0)
    (withdrawn,) = BUS.of(TurnWithdrawn)
    assert withdrawn.utterance_id == provisional.utterance_id
