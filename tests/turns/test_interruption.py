from jarvis.turns.interruption import Interruption
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import RecordingBus

NOW = 1_000_000.0


class Utterance:
    """Utterance tracker recording each begin."""

    def __init__(self):
        self.begins: list[float] = []

    def begin(self, start_ts: float):
        """Records `start_ts`."""
        self.begins.append(start_ts)


class Runner:
    """Reply runner counting stops."""

    def __init__(self):
        self.stops = 0

    async def stop(self):
        """Counts the call."""
        self.stops += 1


def interruption(state: str, unanswered: bool, playing: bool = False):
    machine = TurnStateMachine(RecordingBus(), lambda: None)
    machine.enter(state, NOW)
    machine.unanswered = unanswered
    utterance, runner = Utterance(), Runner()
    cut_in = Interruption(machine, utterance, runner, lambda: playing)
    return cut_in, machine, utterance, runner


async def test_speech_before_the_answer_begins_resumes_from_any_state():
    for state in ["idle", "answer_speaking", "user_paused"]:
        cut_in, machine, utterance, runner = interruption(state, True)
        assert await cut_in.resume(NOW - 0.2, NOW)
        assert (machine.state, utterance.begins, runner.stops) == (
            "user_speaking",
            [NOW - 0.2],
            1,
        )
        assert not await cut_in.resume(NOW, NOW)


async def test_a_playing_answer_is_no_resume():
    cut_in, machine, utterance, runner = interruption("answer_speaking", True, playing=True)
    assert not await cut_in.resume(NOW - 0.2, NOW)
    assert (machine.state, utterance.begins, runner.stops) == ("answer_speaking", [], 0)


async def test_voice_barge_in_ends_the_resume_window_and_starts_an_utterance():
    cut_in, machine, utterance, runner = interruption("answer_speaking", True)
    await cut_in.barge_in("voice", NOW)
    assert (machine.state, machine.unanswered, utterance.begins, runner.stops) == (
        "user_speaking",
        False,
        [NOW],
        1,
    )


async def test_key_barge_in_returns_to_idle():
    cut_in, machine, utterance, runner = interruption("interjecting", False)
    await cut_in.barge_in("key", NOW)
    assert (machine.state, utterance.begins, runner.stops) == ("idle", [], 1)
