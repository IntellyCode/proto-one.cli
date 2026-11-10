import re

from jarvis.contracts import Heard, SignalLine
from jarvis.signals.signal_renderer import SignalRenderer

RENDERER = SignalRenderer()
GUEST = re.compile(r"Guest (\d+)")


def speech_lines(heard: Heard) -> list[SignalLine]:
    """Returns one speech line per run of `heard`: `[Guest N]` for a guest, else `[Person: X]`."""
    lines = []
    for run in heard.runs:
        if guest := GUEST.fullmatch(run.display):
            lines.append(SignalLine(tag="Guest", label=guest[1], text=run.text))
        else:
            lines.append(SignalLine(tag="Person", label=run.display, text=run.text))
    return lines


def opening_prompt(heard: Heard, said: list[str], style: str) -> str:
    """Returns the prompt asking the voice for the turn's first line.

    Args:
        heard: The speakers' words, one line per run.
        said: The lines the voice spoke in the latest turn, in order.
        style: The voice's speaking style.
    """
    return RENDERER.render(
        [
            SignalLine(tag="Style", label=None, text=style),
            *(SignalLine(tag="Said aloud", label=None, text=line) for line in said),
            *speech_lines(heard),
            SignalLine(
                tag="Intent",
                label=None,
                text="Say the turn's first line: a short line that takes up what you just heard.",
            ),
        ]
    )


def answer_prompt(
    heard: Heard,
    unit: str,
    style: str,
    missing: list[str] | None = None,
) -> str:
    """Returns the prompt asking the voice to word one answer sentence for the last speaker."""
    speaker = heard.runs[-1].display
    lines = [
        SignalLine(tag="Style", label=None, text=style),
        *speech_lines(heard),
        SignalLine(
            tag="Intent",
            label=None,
            text="Word this complete sentence of the answer, keeping every fact, name, number "
            f'and its meaning exactly: "{unit.strip()}"',
        ),
        SignalLine(
            tag="Intent",
            label=None,
            text="Judge it by meaning against what you have already said to "
            f"{speaker} this turn. Where it says again what you said, in any words (a greeting, "
            "thanks, a reassurance, an acknowledgement), reply <|nothing|>; where only part of "
            "it is new, say that part; where it is wholly new, word it.",
        ),
    ]
    if missing:
        lines.append(
            SignalLine(
                tag="Intent",
                label=None,
                text="The previous wording dropped or changed these; keep every one exactly: "
                + ", ".join(missing),
            )
        )
    lines.append(
        SignalLine(tag="Intent", label=None, text="Reply with the spoken sentence alone.")
    )
    return RENDERER.render(lines)


def aside_prompt(heard: Heard, excerpt: str, style: str) -> str:
    """Returns the prompt asking the voice for one aside, or the last speaker for more time."""
    speaker = heard.runs[-1].display
    lines = [
        SignalLine(tag="Style", label=None, text=style),
        *speech_lines(heard),
    ]
    if excerpt:
        lines.append(SignalLine(tag="Thinking", label=None, text=excerpt))
        lines.append(
            SignalLine(tag="Intent", label=None, text="Reply with one short aside alone.")
        )
    else:
        lines.append(
            SignalLine(
                tag="Intent",
                label=None,
                text="You have been thinking a while and your answer is not ready. Ask "
                f"{speaker} for a little more time, in a few words, in your own way. Reply "
                "with the request alone.",
            )
        )
    return RENDERER.render(lines)
