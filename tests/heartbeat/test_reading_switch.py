from jarvis.contracts import ReadingPaused
from jarvis.heartbeat.reading_switch import ReadingSwitch
from tests.turns.fakes import RecordingBus


def test_set_publishes_each_edge_once():
    bus = RecordingBus()
    switch = ReadingSwitch(bus)
    assert switch.set(True, 5.0) is True
    assert switch.set(True, 6.0) is False
    (event,) = bus.of(ReadingPaused)
    assert (event.paused, event.ts) == (True, 5.0)


def test_the_switch_starts_unpaused():
    assert ReadingSwitch(RecordingBus()).paused is False
