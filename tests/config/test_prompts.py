import re
from pathlib import Path

from jarvis.personality.prompt_library import PromptLibrary
from tests.fakes.owner import owner

ROOT = Path(__file__).parents[2]
PROMPTS = ROOT / "config" / "prompts"
CORE = ROOT / "config" / "presets" / "jarvis.md"
BANNED = re.compile(
    r"\b(narrator|mouth|bridge|floor line|opener|voice model)\b",
    re.IGNORECASE,
)


def library(tmp_path: Path) -> PromptLibrary:
    return PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis")


def test_no_prompt_file_rendered_prompt_or_core_sheet_uses_a_banned_term(tmp_path):
    prompts = library(tmp_path)
    assert BANNED.findall(CORE.read_text()) == [], CORE.name
    for path in sorted(PROMPTS.glob("*.md")):
        assert BANNED.findall(path.read_text()) == [], path.name
        assert BANNED.findall(prompts.text(path.stem)) == [], path.name


def test_no_prompt_file_or_the_core_sheet_holds_the_literal_assistant_name():
    assert "Jarvis" not in CORE.read_text()
    for path in sorted(PROMPTS.glob("*.md")):
        assert "Jarvis" not in path.read_text(), path.name


def test_a_rendered_prompt_holds_the_configured_name(tmp_path):
    rendered = PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Ada").text("responder")
    assert "You are Ada" in rendered
    assert "{name}" not in rendered
