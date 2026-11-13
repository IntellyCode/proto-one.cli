from jarvis.contracts import SpeechProposal
from jarvis.intentions.intentions import Intentions
from jarvis.memory.database import Database
from tests.intentions.test_intention_clock import Delivered

DUE = 1_763_146_200.0


def parse(text: str) -> float:
    """Returns the time of the one readable date."""
    if text == "2026-11-14T09:30":
        return DUE
    raise ValueError(text)


def time_text(ts: float) -> str:
    """Returns `ts` as a bracketed number."""
    return f"<{ts:.0f}>"


async def accept(proposal: SpeechProposal) -> str:
    """Accepts `proposal`."""
    return "accepted"


async def test_lines_show_open_cue_intentions_for_system_two(database: Database):
    intentions = Intentions(
        database, accept, parse, time_text, lambda: ("C-1", "T-4"), Delivered(),
        clock=lambda: 5_000.0,
    )
    tools = {definition.name: definition for definition in intentions.tools()}
    await tools["hold_intention"].handler(
        {"text": "ask about the draft", "cue": "the grant comes up"}
    )
    await tools["hold_intention"].handler(
        {"text": "call Alex", "at": "2026-11-14T09:30"}
    )
    lines = await intentions.lines(1_000_000.0)
    assert len(lines) == 1
    head = "[Tasks]: intention "
    assert lines[0].startswith(head)
    assert lines[0][len(head) :].startswith("I-")
    assert lines[0].endswith(" waits for: the grant comes up | ask about the draft")
