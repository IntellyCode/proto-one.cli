from datetime import UTC, datetime

from jarvis.intentions.intentions import Intentions
from jarvis.memory.database import Database
from tests.fakes.served import served
from tests.intentions.test_intention_clock import Told

DUE = 1_763_146_200.0


def parse(text: str) -> float:
    """Returns the time of the one readable date."""
    if text == "2026-11-14T09:30":
        return DUE
    raise ValueError(text)


def local(ts: float) -> datetime:
    """Returns `ts` as a datetime in UTC."""
    return datetime.fromtimestamp(ts, UTC)


async def test_held_lists_the_open_clock_intentions_as_time_and_text(database: Database):
    intentions = Intentions(
        database,
        [].append,
        parse,
        local,
        Told(),
        clock=lambda: 5_000.0,
    )
    tools = {definition.name: definition for definition in served(intentions.tools())}
    await tools["hold_intention"].handler({"text": "call Alex", "at": "2026-11-14T09:30"})
    assert await intentions.held() == ["Fri 14 Nov 18:50 | call Alex"]
    assert await intentions.held("%Y-%m-%d") == ["2025-11-14 | call Alex"]


async def test_a_thread_holds_one_open_intention(database: Database):
    intentions = Intentions(database, [].append, parse, local, Told(), clock=lambda: 5_000.0)
    await intentions.hold("ask", DUE, "lease")
    await intentions.hold("call Alex", DUE)
    await intentions.hold("ask again", DUE, "lease")
    assert [line.split(" | ")[1] for line in await intentions.held()] == ["call Alex", "ask again"]
