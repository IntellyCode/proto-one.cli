import shutil
from pathlib import Path

import pytest

from jarvis.personality.prompt_library import PromptLibrary
from tests.fakes.owner import owner

PROMPT = 'Tell {owner} the result. Reply as {"speak": true, "text": "..."}; {owner} decides.\n'
PROMPTS = Path(__file__).parents[2] / "config" / "prompts"
PARADIGM = (
    "# The paradigm\n\n## Common\n\nLines.\n\n## Mind\n\nNothing.\n\n## Reflection\n\nTags.\n"
)


def _library(tmp_path: Path) -> PromptLibrary:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "heartbeat_wiki.md").write_text(PROMPT)
    (prompts / "PARADIGM.md").write_text(PARADIGM)
    return PromptLibrary(prompts, tmp_path / "run", owner())


def test_text_substitutes_owner_and_keeps_json_braces(tmp_path):
    assert _library(tmp_path).text("heartbeat_wiki") == (
        'Tell Denis the result. Reply as {"speak": true, "text": "..."}; Denis decides.\n'
    )


def test_prompts_render_the_owner_before_and_after_the_name_is_known(tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "heartbeat_wiki.md").write_text("Hello {owner}.\n")
    named = owner(None)
    library = PromptLibrary(prompts, tmp_path / "run", named)
    assert library.file("heartbeat_wiki").read_text() == "Hello the owner.\n"
    named.name = "Denis"
    assert library.file("heartbeat_wiki").read_text() == "Hello Denis.\n"


@pytest.mark.parametrize("name", [None, "Denis"])
def test_the_mind_prompt_asks_the_name_while_it_is_unknown(tmp_path, name):
    rendered = PromptLibrary(PROMPTS, tmp_path / "run", owner(name)).text("responder")
    assert "When a `[Context]` line says the owner's name is unknown, ask the owner" in rendered
    assert "{owner}" not in rendered
    assert (f"[Person: {name}]" in rendered) == (name is not None)
    assert ("[Person: the owner]" in rendered) == (name is None)


def test_file_writes_the_rendered_prompt_under_run_prompts(tmp_path):
    library = _library(tmp_path)
    path = library.file("heartbeat_wiki")
    assert path == tmp_path / "run" / "prompts" / "heartbeat_wiki.md"
    assert path.is_absolute()
    assert path.read_text() == library.text("heartbeat_wiki")


def test_file_carries_the_latest_edit(tmp_path):
    library = _library(tmp_path)
    library.file("heartbeat_wiki")
    (tmp_path / "prompts" / "heartbeat_wiki.md").write_text("Hello {owner}.\n")
    assert library.file("heartbeat_wiki").read_text() == "Hello Denis.\n"


@pytest.mark.parametrize(
    ("part", "expected"),
    [
        ("common", "Lines.\n\nSpeak to Denis.\n"),
        ("mind", "Lines.\n\nNothing.\n\nSpeak to Denis.\n"),
        ("reflection", "Lines.\n\nTags.\n\nSpeak to Denis.\n"),
    ],
)
def test_a_paradigm_header_assembles_its_parts_before_the_role_prompt(tmp_path, part, expected):
    library = _library(tmp_path)
    role = f"---\nparadigm: {part}\n---\nSpeak to {{owner}}.\n"
    (tmp_path / "prompts" / "role.md").write_text(role)
    assert library.text("role") == expected


@pytest.mark.parametrize("part", ["common", "mind", "reflection"])
def test_the_paradigm_file_holds_every_part(tmp_path, part):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    shutil.copy(PROMPTS / "PARADIGM.md", prompts)
    (prompts / "role.md").write_text(f"---\nparadigm: {part}\n---\nRole.\n")
    rendered = PromptLibrary(prompts, tmp_path / "run", owner()).text("role")
    assert rendered.startswith("### Lines\n")
    assert rendered.endswith("\n\nRole.\n")
    assert "{owner}" not in rendered


@pytest.mark.parametrize("path", sorted(PROMPTS.glob("*.md")), ids=lambda path: path.stem)
def test_every_prompt_file_loads(tmp_path, path):
    rendered = PromptLibrary(PROMPTS, tmp_path / "run", owner()).text(path.stem)
    assert rendered.strip()
    assert "{owner}" not in rendered


def test_the_prompts_name_the_round_two_tools():
    texts = {path.stem: path.read_text() for path in PROMPTS.glob("*.md")}
    assert "`think`" in texts["worker"]
    for role in ("responder", "reflect"):
        assert "`answer_task`" in texts[role]
        assert "`relaunch_task`" in texts[role]


def test_the_prompts_name_the_memory_layers():
    texts = {path.stem: path.read_text() for path in PROMPTS.glob("*.md")}
    for name in ("recall_deep", "[Core]", "[Index]"):
        assert name in texts["worker"]
    for name in ("recall_deep", "## Your own judgement", "[Said aloud]", "[Action]"):
        assert name in texts["reflect"]
    assert "[Index]" not in texts["reflect"]


def test_the_prompts_name_the_owners_direct_words():
    texts = {path.stem: path.read_text() for path in PROMPTS.glob("*.md")}
    assert "writes to you directly" in texts["worker"]
    assert "wrote to a worker" in texts["reflect"]


def test_the_prompts_name_the_night_tools_and_the_parts():
    texts = {path.stem: path.read_text() for path in PROMPTS.glob("*.md")}
    responder = texts["responder"]
    for name in (
        "direct_curiosity",
        "pause_reading",
        "curiosity_state",
        "shut_down",
        "earlier",
        "find_files",
        "list_folder",
    ):
        assert name in responder
    assert "## What reaches you" in responder
    assert "write access" in responder
    assert "### The parts of Jarvis" in texts["PARADIGM"]
    assert "write access" in texts["worker"]
    assert "## The parts that feed the quick self" in texts["reflect"]
    assert "[Index]" not in texts["reflect"]


def test_the_heartbeat_prompt_asks_for_on_subject():
    text = (PROMPTS / "heartbeat_wiki.md").read_text()
    assert "### Interest" in text
    assert "on_subject" in text


def test_the_heartbeat_prompt_has_three_steps():
    text = (PROMPTS / "heartbeat_wiki.md").read_text()
    assert "## Step 1: choose" in text
    for name in ("list_folder", "find_files", "offset and limit"):
        assert name in text


def test_the_prompts_say_remember_saves_at_once():
    texts = {path.stem: path.read_text() for path in PROMPTS.glob("*.md")}
    for name in ("responder", "PARADIGM", "reflect"):
        assert "is a memory at once" in texts[name]
        assert "up to date while you talk" not in texts[name]


def test_one_worker_sheet_carries_the_mechanics():
    text = (PROMPTS / "worker.md").read_text()
    for name in ("## Your folders", "## When you are done", "find_files", "list_folder", "think"):
        assert name in text


def test_the_kind_sheets_are_gone():
    for name in ("worker_answer.md", "worker_code.md", "worker_research.md", "worker_write.md"):
        assert not (PROMPTS / name).exists()


def test_the_routing_names_the_model_guide():
    text = (PROMPTS / "responder.md").read_text()
    assert "haiku for quick and simple work" in text
    routing = text.split("## How you route", 1)[1].split("\n## ", 1)[0]
    assert "kind" not in routing
