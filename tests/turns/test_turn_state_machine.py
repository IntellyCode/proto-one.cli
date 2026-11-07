from jarvis.contracts import TurnStateChanged
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import RecordingBus


def machine(bus: RecordingBus, speaking: list[str]) -> TurnStateMachine:
    return TurnStateMachine(bus, 10.0, lambda: speaking.append("speaking"))


def test_each_change_publishes_and_idle_records_its_time():
    bus, speaking = RecordingBus(), []
    states = machine(bus, speaking)
    assert (states.state, states.idle_since) == ("idle", 10.0)
    states.enter("user_speaking", 11.0)
    states.enter("idle", 12.0)
    assert [(e.ts, e.old, e.new) for e in bus.of(TurnStateChanged)] == [
        (11.0, "idle", "user_speaking"),
        (12.0, "user_speaking", "idle"),
    ]
    assert states.idle_since == 12.0


def test_entering_the_current_state_does_nothing():
    bus, speaking = RecordingBus(), []
    states = machine(bus, speaking)
    states.enter("idle", 11.0)
    assert bus.events == []
    assert states.idle_since == 10.0


def test_every_speaking_state_entered_calls_on_speaking():
    bus, speaking = RecordingBus(), []
    states = machine(bus, speaking)
    for new in ["bridge_speaking", "answer_speaking", "answer_speaking", "idle", "interjecting"]:
        states.enter(new, 11.0)
    assert speaking == ["speaking"] * 3
