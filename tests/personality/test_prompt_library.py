from pathlib import Path

import pytest

from jarvis.personality.prompt_library import PromptLibrary
from tests.fakes.owner import owner

PROMPT = 'Tell {owner} the result. Reply as {"speak": true, "text": "..."}; {owner} decides.\n'
PROMPTS = Path(__file__).parents[2] / "config" / "prompts"
PARADIGM = "# The paradigm\n\n## Common\n\nLines.\n\n## Mind\n\nNothing.\n"


def _library(tmp_path: Path) -> PromptLibrary:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "heartbeat_wiki.md").write_text(PROMPT)
    (prompts / "PARADIGM.md").write_text(PARADIGM)
    return PromptLibrary(prompts, tmp_path / "run", owner(), "Jarvis")


def test_text_substitutes_owner_and_keeps_json_braces(tmp_path):
    assert _library(tmp_path).text("heartbeat_wiki") == (
        'Tell Alex the result. Reply as {"speak": true, "text": "..."}; Alex decides.\n'
    )


def test_prompts_render_the_owner_before_and_after_the_name_is_known(tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "heartbeat_wiki.md").write_text("Hello {owner}.\n")
    named = owner(None)
    library = PromptLibrary(prompts, tmp_path / "run", named, "Jarvis")
    assert library.file("heartbeat_wiki").read_text() == "Hello the owner.\n"
    named.name = "Alex"
    assert library.file("heartbeat_wiki").read_text() == "Hello Alex.\n"


@pytest.mark.parametrize("name", [None, "Alex"])
def test_the_mind_prompt_names_the_owner_by_his_label(tmp_path, name):
    rendered = PromptLibrary(PROMPTS, tmp_path / "run", owner(name), "Jarvis").text("responder")
    assert "{owner}" not in rendered
    assert (f"[Person: {name}]" in rendered) == (name is not None)
    assert ("[Person: the owner]" in rendered) == (name is None)


def test_file_writes_the_rendered_prompt_under_run_prompts(tmp_path):
    library = _library(tmp_path)
    path = library.file("heartbeat_wiki")
    assert path == tmp_path / "run" / "prompts" / "heartbeat_wiki.md"
    assert path.is_absolute()
    assert path.read_text() == library.text("heartbeat_wiki")


@pytest.mark.parametrize(
    ("part", "expected"),
    [
        ("common", "Lines.\n\nSpeak to Alex.\n"),
        ("mind", "Lines.\n\nNothing.\n\nSpeak to Alex.\n"),
    ],
)
def test_a_paradigm_header_assembles_its_parts_before_the_role_prompt(tmp_path, part, expected):
    library = _library(tmp_path)
    role = f"---\nparadigm: {part}\n---\nSpeak to {{owner}}.\n"
    (tmp_path / "prompts" / "role.md").write_text(role)
    assert library.text("role") == expected


def test_every_prompt_file_loads(tmp_path):
    for path in sorted(PROMPTS.glob("*.md")):
        rendered = PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis").text(path.stem)
        assert rendered.strip(), path.stem
        assert "{owner}" not in rendered, path.stem


def test_an_include_line_becomes_the_named_prompt(tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "shared.md").write_text("## Shared\n\n{owner} decides.\n")
    (prompts / "role.md").write_text("Intro.\n\n{include: shared}\n\nOutro.\n")
    rendered = PromptLibrary(prompts, tmp_path / "run", owner(), "Jarvis").text("role")
    assert rendered == "Intro.\n\n## Shared\n\nAlex decides.\n\nOutro.\n"


def test_the_mind_prompt_carries_who_decides(tmp_path):
    rendered = PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis").text("responder")
    assert "## Who decides" in rendered
    assert "{include:" not in rendered
