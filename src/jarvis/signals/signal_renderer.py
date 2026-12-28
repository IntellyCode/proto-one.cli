from jarvis.contracts import SignalLine


class SignalRenderer:
    """Renders `SignalLine` records into the paradigm's `[tag]: text` lines.

    A `Person` line renders as `[Person: <label>]: text`, a `Session` line as
    `[Session <name>]: text`, an `Agent` line as `[Agent <name>]: text`, and every other line as
    `[<tag>]: text`.
    """

    def render(self, lines: list[SignalLine]) -> str:
        """Returns `lines` as paradigm text, one line after another, joined by newlines."""
        return "\n".join(f"[{_head(line)}]: {line.text}" for line in lines)


def _head(line: SignalLine) -> str:
    if line.tag == "Person":
        return f"Person: {line.label}"
    if line.tag == "Session":
        return f"Session {line.label}"
    if line.tag == "Agent":
        return f"Agent {line.label}"
    return line.tag
