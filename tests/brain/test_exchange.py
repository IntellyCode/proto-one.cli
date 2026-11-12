import pytest

from jarvis.brain.exchange import Exchange
from jarvis.contracts import ExchangeRecorded
from tests.turns.fakes import RecordingBus


@pytest.mark.parametrize("order", ["bind then end", "end then bind"])
async def test_the_publish_comes_once_after_bind_and_end(order):
    bus = RecordingBus()
    exchange = Exchange(bus, always=True)
    exchange.said.append("[Said aloud]: Fine.")
    if order == "bind then end":
        exchange.bind("C-1", "T-1")
        assert bus.events == []
        exchange.end()
    else:
        exchange.end()
        assert bus.events == []
        exchange.bind("C-1", "T-1")
    assert len(bus.of(ExchangeRecorded)) == 1
    exchange.end()
    exchange.bind("C-2", "T-2")
    assert len(bus.of(ExchangeRecorded)) == 1


async def test_an_exchange_with_nothing_said_or_done_publishes_nothing():
    bus = RecordingBus()
    exchange = Exchange(bus, always=False)
    exchange.bind("C-1", "T-1")
    exchange.end()
    assert bus.events == []


async def test_the_publish_waits_for_every_cut_query_s_heard_text():
    bus = RecordingBus()
    exchange = Exchange(bus, always=True)
    exchange.said.append("[Said aloud]: part")
    exchange.bind("C-1", "T-1")
    exchange.hold()
    exchange.hold()
    exchange.end()
    assert bus.events == []
    exchange.release()
    assert bus.events == []
    exchange.release()
    [event] = bus.of(ExchangeRecorded)
    assert (event.conversation_id, event.turn_id) == ("C-1", "T-1")
    assert event.lines == ["[Said aloud]: part"]
