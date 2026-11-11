import re
from pathlib import Path

PROMPTS = Path(__file__).parents[2] / "config" / "prompts"
NEGATION = re.compile(r"\b(never|don't|do not|avoid\w*|not)\b", re.IGNORECASE)
REVIEWED = {
    (
        "lessons_capture.md",
        '- `explicit`: true when {owner} states it as a rule, with words such as "stop", "always", '
        '"never",',
    ): "quoted speech",
    (
        "lessons_capture.md",
        '{owner} marked it general ("always", "from now on", "remember", "never") or stated a '
        "standing like",
    ): "quoted speech",
    (
        "voice.md",
        "leaves the facts and the decisions to your mind. The first line never promises an action, "
        "states",
    ): "the first line speaks before the mind decides; a promise it makes can be contradicted",
    (
        "voice.md",
        "yes or no exactly as written, and never reverse them.",
    ): "the voice words the mind's decided sentence; a reversal changes what Jarvis says",
}


def _hits() -> list[tuple[str, str]]:
    return [
        (path.name, line.strip())
        for path in sorted(PROMPTS.glob("*.md"))
        for line in path.read_text().splitlines()
        if NEGATION.search(line)
    ]


def test_every_negated_line_of_a_prompt_is_reviewed():
    assert [hit for hit in _hits() if hit not in REVIEWED] == []
