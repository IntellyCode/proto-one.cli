import re
from pathlib import Path

PROMPTS = Path(__file__).parents[2] / "config" / "prompts"
NEGATION = re.compile(r"\b(never|don't|do not|avoid\w*|not)\b", re.IGNORECASE)
REVIEWED = {
    (
        "reflector.md",
        '- 2026-03-08 19:25 {owner}: "Maybe from what I bought last week, I\'m not sure."',
    ): "the owner's quoted words in an example",
    (
        "agent.md",
        "short of work beyond it, because a quiet change of scope is a decision {owner} never "
        "made. Take",
    ): "reason clause of a positive rule",
    ("agent.md", "the report, never for its speed."): "reason clause of a positive rule",
    (
        "responder.md",
        "whole, and stop there, because a quiet change of scope is a decision he never made. A "
        "reminder he",
    ): "reason clause of a positive rule",
    (
        "responder.md",
        "When a Chrome tool answers that the extension is not connected, call "
        "`list_connected_browsers`,",
    ): "quoted answer of a tool",
    (
        "interpretation.md",
        "something he had felt and never said.",
    ): "what the owner lives through or has said",
    (
        "interpretation.md",
        "busy with something else. He may have circled such a question, tried an answer, or never "
        "noticed it.",
    ): "what the owner lives through or has said",
    (
        "interpretation.md",
        "including those he never mentioned, and give the reason.",
    ): "what the owner lives through or has said",
    (
        "interpretation.md",
        '"he". He has forgotten the evening it happened, and the next reader was never there, '
        "so the essay",
    ): "what the owner lives through or has said",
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
        "An unfinished thought, or a speaker still searching for words, gets `<|nothing|>` too, "
        "and you wait for the rest."
    ) in text


def test_responder_keeps_a_finished_agent_silent_by_default():
    text = " ".join((PROMPTS / "responder.md").read_text().split())
    assert (
        "Nothing said: you keep the result and reply `<|nothing|>`. Asked for a ping: you call "
        "`chime` and reply `<|nothing|>`, and give the result when he turns to you. Asked to be "
        "told: you say the result in a sentence once the floor is free."
    ) in text


def test_responder_holds_no_agent_tool_of_the_cli_and_names_the_agent_tools():
    text = (PROMPTS / "responder.md").read_text()
    assert "`Agent`" not in text and "run_in_background" not in text
    assert "`agent_start`" in text and "`agent_answer`" in text


def test_the_moved_manner_sentences_leave_responder_for_the_preferences_file():
    responder = (PROMPTS / "responder.md").read_text()
    preferences = (PROMPTS.parent / "presets" / "jarvis.preferences.md").read_text()
    moved = (
        "I didn't quite catch that",
        "Eleven degrees and rain until four.",
        "Shared state, most likely",
    )
    assert [text for text in moved if text in responder] == []
    assert all(text in preferences for text in moved)
