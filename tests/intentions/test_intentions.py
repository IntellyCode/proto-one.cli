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


def time_text(ts: float) -> str:
    """Returns `ts` as a bracketed number."""
    return f"<{ts:.0f}>"


async def test_held_lists_the_open_clock_intentions_as_time_and_text(database: Database):
    intentions = Intentions(
        database,
        [].append,
        parse,
        time_text,
        lambda: ("C-1", "T-4"),
        Told(),
        clock=lambda: 5_000.0,
    )
    tools = {definition.name: definition for definition in served(intentions.tools())}
    await tools["hold_intention"].handler({"text": "call Alex", "at": "2026-11-14T09:30"})
    assert await intentions.held() == [f"<{DUE:.0f}> | call Alex"]
