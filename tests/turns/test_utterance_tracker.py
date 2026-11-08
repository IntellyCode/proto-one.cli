from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import Token
from jarvis.turns.eot_verdict import EotVerdict
from jarvis.turns.turn_state_machine import TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker
from tests.turns.fakes import RecordingBus, tokens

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
            hold_reason="filler" if self.action == "hold" else None,
        )


class Commits:
    """Commit sequence recording each commit."""

    def __init__(self):
        self.commits: list[tuple[str, float]] = []
        self.heard: list[str] = []

    async def commit(self, mode: str, now: float, heard: str):
        """Records the commit."""
        self.commits.append((mode, now))
        self.heard.append(heard)


def tracker() -> tuple[UtteranceTracker, TurnStateMachine, Pause, Judge, Commits]:
    machine = TurnStateMachine(RecordingBus(), NOW, lambda: None)
    pause, judge, commits = Pause(), Judge(), Commits()
    return UtteranceTracker(TURNS, machine, pause, judge, commits), machine, pause, judge, commits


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
    utterance.heard(tokens("old words", NOW), "old words")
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
    utterance.heard(heard, "what is the plan")
    machine.enter("user_paused", NOW + 1.2)
    await utterance.decide(NOW + 1.3)
    judge.action = "commit"
    await utterance.decide(NOW + 1.4)
    assert judge.calls[0] == (NOW + 1.3, "user_paused", heard, NOW)
    assert commits.commits == [("confident", NOW + 1.4)]
    assert commits.heard == ["what is the plan"]


async def test_a_commit_carries_the_corrected_text_beside_the_raw_tokens():
    utterance, machine, _, judge, commits = tracker()
    raw = tokens("what did Jilbo write", NOW + 1)
    utterance.begin(NOW)
    utterance.heard(raw, "what did Gilboa write")
    machine.enter("user_paused", NOW + 1.2)
    judge.action = "commit"
    await utterance.decide(NOW + 1.3)
    assert judge.calls[0][2] == raw
    assert commits.heard == ["what did Gilboa write"]


async def test_a_hold_enters_user_thinking_only_from_user_paused():
    utterance, machine, _, judge, commits = tracker()
    judge.action = "hold"
    machine.enter("user_paused", NOW)
    await utterance.decide(NOW + 0.3)
    assert machine.state == "user_thinking"
    await utterance.decide(NOW + 0.4)
    assert (machine.state, commits.commits) == ("user_thinking", [])
