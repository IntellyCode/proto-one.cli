from jarvis.turns.interruption import Interruption
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import RecordingBus

NOW = 1_000_000.0


class Pause:
    """Pause recorder whose commit window is `open`; records each resume."""

    def __init__(self, open_window: bool):
        self.open = open_window
        self.resumes: list[float] = []

    async def resume(self, now: float) -> bool:
        """Records the call and returns `open`."""
        self.resumes.append(now)
        return self.open

    async def taken_back(self, now: float):
        """Records the call."""
        self.resumes.append(now)


class Utterance:
    """Utterance tracker recording each begin."""

    def __init__(self):
        self.begins: list[float] = []

    def begin(self, start_ts: float):
        """Records `start_ts`."""
        self.begins.append(start_ts)


class Runner:
    """Reply runner counting cuts."""

    def __init__(self):
        self.cuts = 0

    async def cut(self):
        """Counts the call."""
        self.cuts += 1


def interruption(state: str, open_window: bool):
    machine = TurnStateMachine(RecordingBus(), NOW, lambda: None)
    machine.enter(state, NOW)
    pause, utterance, runner = Pause(open_window), Utterance(), Runner()
    return Interruption(machine, pause, utterance, runner), machine, pause, utterance, runner


async def test_speech_inside_the_window_resumes_from_any_state():
    for state in ["idle", "answer_speaking", "user_paused"]:
        cut_in, machine, _, utterance, runner = interruption(state, True)
        assert await cut_in.resume(NOW - 0.2, NOW)
        assert (machine.state, utterance.begins, runner.cuts) == ("user_speaking", [NOW - 0.2], 1)


async def test_speech_outside_the_window_leaves_everything():
    cut_in, machine, _, utterance, runner = interruption("answer_speaking", False)
    assert not await cut_in.resume(NOW, NOW)
    assert (machine.state, utterance.begins, runner.cuts) == ("answer_speaking", [], 0)


async def test_voice_barge_in_ends_the_window_and_starts_an_utterance():
    cut_in, machine, pause, utterance, runner = interruption("bridge_speaking", False)
    await cut_in.barge_in("voice", NOW)
    assert (machine.state, pause.resumes, utterance.begins, runner.cuts) == (
        "user_speaking",
        [NOW],
        [NOW],
        1,
    )


async def test_key_barge_in_returns_to_idle():
    cut_in, machine, pause, utterance, runner = interruption("interjecting", False)
    await cut_in.barge_in("key", NOW)
    assert (machine.state, pause.resumes, utterance.begins, runner.cuts) == ("idle", [], [], 1)


async def test_barge_in_outside_the_speaking_states_does_nothing():
    cut_in, machine, _, _, runner = interruption("user_paused", False)
    await cut_in.barge_in("key", NOW)
    assert (machine.state, runner.cuts) == ("user_paused", 0)
