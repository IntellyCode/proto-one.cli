from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import Heard, PartialTranscript, Token
from jarvis.turns.eot_verdict import EotVerdict
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_state_machine import TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker
from tests.fakes.owner import owner
from tests.turns.fakes import FakePeople, RecordingBus, spoken, tokens, words

TURNS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns
NOW = 1_000_000.0


class Pause:
    """Pause recorder that records each opened and closed pause."""

    def __init__(self):
        self.opened: list[float] = []
        self.closed: list[tuple[object, ...]] = []

    def open(self, started_ts: float):
        """Records `started_ts`."""
        self.opened.append(started_ts)

    async def close(self, *args: object):
        """Records the call."""
        self.closed.append(args)


class Judge:
    """Pause judge returning `action` and recording each decision's inputs."""

    def __init__(self):
        self.action = "wait"
        self.resets = 0
        self.calls: list[tuple[float, str, list[Token], float]] = []

    def reset(self):
        """Counts the call."""
        self.resets += 1

    async def decide(
        self, now: float, state: str, heard: list[Token], utterance_start: float
    ) -> EotVerdict:
        """Records the call and returns a verdict of `action`."""
        self.calls.append((now, state, heard, utterance_start))
        return EotVerdict(
            action=self.action,
            mode="confident" if self.action == "commit" else None,
            p_end=0.5,
            required_ms=600.0,
            hold_reason="low_p_end" if self.action == "hold" else None,
        )


class Commits:
    """Commit sequence recording each commit, its VAD stop and its last partial's text."""

    def __init__(self):
        self.commits: list[tuple[str, float, float | None, str | None]] = []

    async def commit(
        self,
        mode: str,
        now: float,
        speech_end_ts: float | None = None,
        partial: PartialTranscript | None = None,
    ):
        """Records the commit."""
        self.commits.append(
            (mode, now, speech_end_ts, None if partial is None else partial.text)
        )


class Responder:
    """Responder recording the words and audio end of each anticipation and each withdrawal."""

    def __init__(self):
        self.drafts: list[str] = []
        self.audio_ends: list[float] = []
        self.discards = 0

    def anticipate(self, heard: Heard, audio_end_ts: float):
        """Records the words of `heard` and the audio they cover."""
        self.drafts.append(spoken(heard))
        self.audio_ends.append(audio_end_ts)

    def withdraw(self):
        """Counts the call."""
        self.discards += 1


def hear(
    utterance: UtteranceTracker, raw: list[Token], text: str, audio_end_ts: float = 0.0
):
    """Gives `utterance` the partial of `raw` tokens corrected to `text`."""
    partial = PartialTranscript(
        ts=NOW,
        utterance_id="U-1",
        text=text,
        words=words(text, NOW),
        tokens=raw,
        audio_end_ts=audio_end_ts,
    )
    utterance.heard(partial)


def runs() -> SpeakerRuns:
    return SpeakerRuns(FakePeople(), owner())


def tracker() -> tuple[UtteranceTracker, TurnStateMachine, Pause, Judge, Commits]:
    machine = TurnStateMachine(RecordingBus(), NOW, lambda: None)
    pause, judge, commits = Pause(), Judge(), Commits()
    utterance = UtteranceTracker(TURNS, machine, pause, judge, commits, Responder(), runs())
    return utterance, machine, pause, judge, commits


def drafting() -> tuple[UtteranceTracker, TurnStateMachine, Responder]:
    machine = TurnStateMachine(RecordingBus(), NOW, lambda: None)
    responder = Responder()
    utterance = UtteranceTracker(TURNS, machine, Pause(), Judge(), Commits(), responder, runs())
    utterance.begin(NOW)
    machine.enter("user_speaking", NOW)
    return utterance, machine, responder


def test_the_pause_onset_anticipates_from_the_corrected_text():
    utterance, _, responder = drafting()
    hear(utterance,tokens("what did Jilbo write", NOW), "what did Gilboa write")
    assert responder.drafts == []
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    assert responder.drafts == ["what did Gilboa write"]


def test_the_draft_passes_the_partials_audio_end():
    utterance, _, responder = drafting()
    hear(
        utterance,
        tokens("what did Gilboa write", NOW),
        "what did Gilboa write",
        audio_end_ts=4.5,
    )
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    assert responder.audio_ends == [4.5]


def test_changed_words_in_the_pause_anticipate_again_and_unchanged_words_keep_the_reply():
    utterance, _, responder = drafting()
    hear(utterance,tokens("what did", NOW), "what did")
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    hear(utterance,tokens("what did", NOW), "what did")
    hear(utterance,tokens("what did Gilboa write", NOW), "what did Gilboa write")
    assert responder.drafts == ["what did", "what did Gilboa write"]


def test_a_pause_without_words_waits_for_the_first_partial_to_anticipate():
    utterance, _, responder = drafting()
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    assert responder.drafts == []
    hear(utterance,tokens("hello", NOW), "hello")
    assert responder.drafts == ["hello"]


async def test_a_resume_withdraws_the_reply_and_the_next_pause_anticipates_anew():
    utterance, _, responder = drafting()
    hear(utterance,tokens("what did", NOW), "what did")
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    await utterance.speech_started(NOW + 1.5, NOW + 1.5)
    assert responder.discards == 1
    hear(utterance,tokens("what did", NOW), "what did")
    utterance.stopped(NOW + 2)
    utterance.open_pause(NOW + 2.3)
    assert responder.drafts == ["what did", "what did"]


async def test_a_partial_revised_after_the_commit_anticipates_nothing():
    machine = TurnStateMachine(RecordingBus(), NOW, lambda: None)
    judge, responder = Judge(), Responder()
    commits = Commits()

    class Answering(Commits):
        async def commit(
            self,
            mode: str,
            now: float,
            speech_end_ts: float | None = None,
            partial: PartialTranscript | None = None,
        ):
            machine.enter("answer_speaking", now)
            await commits.commit(mode, now, speech_end_ts, partial)

    utterance = UtteranceTracker(TURNS, machine, Pause(), judge, Answering(), responder, runs())
    utterance.begin(NOW)
    machine.enter("user_speaking", NOW)
    hear(utterance, tokens("German, you there?", NOW), "German, you there?")
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    judge.action = "commit"
    await utterance.decide(NOW + 2)
    hear(utterance, tokens("Jeremy? You there? Really good.", NOW), "Jeremy? You there?")
    assert responder.drafts == ["German, you there?"]


def test_a_pause_opens_silence_enter_ms_after_the_vad_stop():
    utterance, machine, pause, judge, _ = tracker()
    machine.enter("user_speaking", NOW)
    utterance.begin(NOW)
    utterance.open_pause(NOW + 1)
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.1)
    assert machine.state == "user_speaking"
    utterance.open_pause(NOW + 1.25)
    assert (machine.state, pause.opened, judge.resets) == ("user_paused", [NOW + 1], 1)


def test_a_vad_stop_outside_user_speaking_is_ignored():
    utterance, machine, pause, _, _ = tracker()
    utterance.stopped(NOW)
    machine.enter("user_speaking", NOW)
    utterance.open_pause(NOW + 1)
    assert pause.opened == []


async def test_speech_from_idle_begins_an_utterance():
    utterance, machine, pause, judge, _ = tracker()
    hear(utterance,tokens("old words", NOW), "old words")
    await utterance.speech_started(NOW + 1, NOW + 1)
    machine.enter("user_paused", NOW + 2)
    await utterance.decide(NOW + 2)
    assert judge.calls[0][2:] == ([], NOW + 1)
    assert pause.closed == []


async def test_speech_in_a_pause_closes_it_as_resumed_and_clears_the_vad_stop():
    utterance, machine, pause, judge, _ = tracker()
    utterance.begin(NOW)
    machine.enter("user_speaking", NOW)
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    await utterance.speech_started(NOW + 1.5, NOW + 1.5)
    assert machine.state == "user_speaking"
    assert pause.closed == [(NOW + 1.5, "resume", None, None, "user_resumed")]
    utterance.open_pause(NOW + 3)
    assert pause.opened == [NOW + 1]
    machine.enter("user_paused", NOW + 3)
    await utterance.decide(NOW + 3)
    assert judge.calls[0][3] == NOW


async def test_decide_passes_the_utterance_and_commits():
    utterance, machine, _, judge, commits = tracker()
    heard = tokens("what is the plan", NOW + 1)
    utterance.begin(NOW)
    hear(utterance,heard, "what is the plan")
    machine.enter("user_paused", NOW + 1.2)
    await utterance.decide(NOW + 1.3)
    judge.action = "commit"
    await utterance.decide(NOW + 1.4)
    assert judge.calls[0] == (NOW + 1.3, "user_paused", heard, NOW)
    assert commits.commits == [("confident", NOW + 1.4, None, "what is the plan")]


async def test_a_commit_passes_the_vad_stop_to_the_commit_sequence():
    utterance, machine, _, judge, commits = tracker()
    utterance.begin(NOW)
    machine.enter("user_speaking", NOW)
    hear(utterance, tokens("what is the plan", NOW + 1), "what is the plan")
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    judge.action = "commit"
    await utterance.decide(NOW + 1.4)
    assert commits.commits == [("confident", NOW + 1.4, NOW + 1, "what is the plan")]


async def test_a_commit_passes_the_last_partial_to_the_commit_sequence():
    utterance, machine, _, judge, commits = tracker()
    utterance.begin(NOW)
    machine.enter("user_speaking", NOW)
    hear(utterance, tokens("what did I say", NOW + 1), "what did I say")
    utterance.stopped(NOW + 1)
    utterance.open_pause(NOW + 1.3)
    hear(utterance, tokens("what did I say now", NOW + 1.4), "what did I say now")
    judge.action = "commit"
    await utterance.decide(NOW + 2)
    assert commits.commits[-1][3] == "what did I say now"


async def test_a_commit_carries_the_corrected_text_beside_the_raw_tokens():
    utterance, machine, _, judge, commits = tracker()
    raw = tokens("what did Jilbo write", NOW + 1)
    utterance.begin(NOW)
    hear(utterance,raw, "what did Gilboa write")
    machine.enter("user_paused", NOW + 1.2)
    judge.action = "commit"
    await utterance.decide(NOW + 1.3)
    assert judge.calls[0][2] == raw


async def test_a_hold_enters_user_thinking_only_from_user_paused():
    utterance, machine, _, judge, commits = tracker()
    judge.action = "hold"
    machine.enter("user_paused", NOW)
    await utterance.decide(NOW + 0.3)
    assert machine.state == "user_thinking"
    await utterance.decide(NOW + 0.4)
    assert (machine.state, commits.commits) == ("user_thinking", [])
