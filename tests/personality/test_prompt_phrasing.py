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
        "responder.md",
        "the work with `message_task`. A staged action he never asked for, you drop with "
        "`drop_action` and",
    ): "directive on an unrequested staged action",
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


def test_responder_waits_on_an_unfinished_thought():
    text = " ".join((PROMPTS / "responder.md").read_text().split())
    assert (
        "When the words so far are clearly an unfinished thought, or the speaker is still "
        "searching for words, the reply is `<|nothing|>` and you wait for the rest."
    ) in text
