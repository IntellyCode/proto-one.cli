import json
import re

from jarvis.ui.palette import BRASS, FAILED, STEEL
from jarvis.ui.status_marks import humanize

RUNNING = "(running)"


def look(name: str, args: str, result: str) -> tuple[str, str, str]:
    """Returns the title, the status glyph and the status colour of a tool frame.

    A call reads `Tool · first argument`; an `agent_start` call reads `Core N · title` and takes
    its status from the outcome line it holds as result (`runs`, `asks`, `finished`, `failed`,
    `stopped`). A call whose result is `(running)` shows `●` in brass and one whose result opens
    with `Error` shows `✕` in muted red; any other call shows `✓` in steel.
    """
    core = re.match(r"agent_start · (Core \d+)", name)
    if core:
        title = f"{core[1]} · {_field(args, 'title') or humanize(_field(args, 'name') or 'agent')}"
        for word, look_ in (
            ("finished", ("✓", STEEL)),
            ("asks", ("◐", BRASS)),
            ("failed", ("✕", FAILED)),
            ("stopped", ("✕", FAILED)),
        ):
            if word in result:
                return (title, *look_)
        return title, "●", BRASS
    glyph, color = "✓", STEEL
    if result == RUNNING:
        glyph, color = "●", BRASS
    elif result.lower().startswith("error"):
        glyph, color = "✕", FAILED
    return f"{name} · {_summary(args)}", glyph, color


def _field(args: str, key: str) -> str | None:
    try:
        value = json.loads(args).get(key)
    except (ValueError, AttributeError):
        return None
    return str(value) if value is not None else None


def _summary(args: str) -> str:
    try:
        parsed = json.loads(args)
        text = next((str(v) for v in parsed.values()), "") if isinstance(parsed, dict) else args
    except ValueError:
        text = args
    return " ".join(text.split())
