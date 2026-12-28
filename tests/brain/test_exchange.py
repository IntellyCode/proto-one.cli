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
