from jarvis.contracts import TurnStateChanged
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import RecordingBus


def machine(bus: RecordingBus) -> TurnStateMachine:
    return TurnStateMachine(bus)


def test_each_change_publishes():
    bus = RecordingBus()
    states = machine(bus)
    assert states.state == "idle"
    states.enter("user_speaking", 11.0)
    states.enter("idle", 12.0)
    assert [(e.ts, e.old, e.new) for e in bus.of(TurnStateChanged)] == [
        (11.0, "idle", "user_speaking"),
        (12.0, "user_speaking", "idle"),
    ]
