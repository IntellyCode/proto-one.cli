from jarvis.contracts import AgentRecord
from jarvis.ui.palette import BRASS, BRASS_HI, FAILED, INK_DIM, STEEL

PULSE_S = 1.0


def pulse(now: float) -> str:
    """Returns the brass shade of the soft pulse at time `now`, alternating each second."""
    return BRASS_HI if int(now / PULSE_S) % 2 else BRASS


def asking(record: AgentRecord) -> bool:
    """Returns whether `record` holds an unanswered question."""
    return any(q.answer is None for q in record.questions)


def mark(record: AgentRecord, now: float) -> tuple[str, str, str]:
    """Returns the glyph, the word and the colour of the status of `record` at time `now`.

    A running agent reads `● running` in the pulsing brass, an asking one `◐ asks` in brass, a
    finished one `✓ done` in steel, a failed one `✕ failed` in muted red, a stopped one
    `○ stopped` in dim ink.
    """
    if asking(record):
        return "◐", "asks", BRASS
    match record.status:
        case "starting" | "running":
            return "●", "running", pulse(now)
        case "failed":
            return "✕", "failed", FAILED
        case "stopped":
            return "○", "stopped", INK_DIM
        case _:
            return "✓", "done", STEEL


def humanize(name: str) -> str:
    """Returns an agent `name` as a title: separators become spaces and the first letter capital."""
    words = name.replace("_", " ").replace("-", " ").strip()
    return words[:1].upper() + words[1:]
