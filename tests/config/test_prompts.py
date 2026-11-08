import re
from pathlib import Path

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.config import JarvisConfig
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import TERM_PATTERNS, PromptLibrary

ROOT = Path(__file__).parents[2]
PROMPTS = ROOT / "config" / "prompts"
CORE = ROOT / "config" / "personality" / "core.md"
BANNED = re.compile(
    r"\b(narrator|mouth|haiku|opus|sonnet|bridge|floor line|opener|voice model)\b",
    re.IGNORECASE,
)


class _EmptyBlock:
    def __init__(self) -> None:
        self.text = ""
        self.ids: list[str] = []


class _EmptySession:
    async def for_session(self) -> _EmptyBlock:
        return _EmptyBlock()


class _EmptyMemories:
    async def get(self, ids: list[str]) -> list:
        return []


class _Personality:
    """The parts of the personality that the responder session prompt reads."""

    def __init__(self, core: Path) -> None:
        self.core = CoreCharacter(core)
        self.character = _EmptySession()
        self.self_model = _EmptySession()


def library(tmp_path: Path) -> PromptLibrary:
    return PromptLibrary(PROMPTS, tmp_path / "run", "Denis")


def responder_context(config: JarvisConfig, tmp_path: Path) -> ContextAssembler:
    paths = config.paths.model_copy(
        update={"data_dir": tmp_path / "data", "config_dir": PROMPTS.parent}
    )
    changed = config.model_copy(update={"paths": paths})
    prompts = PromptLibrary(PROMPTS, tmp_path / "run", changed.owner.name)
    return ContextAssembler(
        _Personality(changed.paths.config_dir / "personality" / "core.md"),
        None,
        None,
        _EmptyMemories(),
        None,
        None,
        None,
        None,
        None,
        None,
        prompts,
        changed,
    )


def test_no_prompt_file_rendered_prompt_or_core_sheet_uses_a_banned_term(tmp_path):
    prompts = library(tmp_path)
    assert BANNED.findall(CORE.read_text()) == [], CORE.name
    for path in sorted(PROMPTS.glob("*.md")):
        assert BANNED.findall(path.read_text()) == [], path.name
        assert BANNED.findall(prompts.text(path.stem)) == [], path.name


async def test_the_rendered_responder_session_prompt_uses_no_banned_term(
    base_config: JarvisConfig, tmp_path: Path
):
    context = responder_context(base_config, tmp_path)
    rendered = (await context.session_prompt("responder-1", None, [])).path.read_text()
    assert BANNED.findall(rendered) == []


def test_every_prompt_term_is_defined_in_the_glossary(tmp_path):
    prompts = library(tmp_path)
    defined = (PROMPTS / "glossary.md").read_text()
    for term in TERM_PATTERNS:
        assert f"## {term}\n" in defined
    for path in sorted(PROMPTS.glob("*.md")):
        if path.stem == "glossary":
            continue
        body = path.read_text()
        rendered = prompts.text(path.stem)
        for term, pattern in TERM_PATTERNS.items():
            if pattern.search(body):
                assert f"## {term}\n" in rendered, (path.name, term)


def test_a_prompt_using_an_undefined_term_is_refused(tmp_path):
    config = tmp_path / "prompts"
    config.mkdir()
    (config / "glossary.md").write_text("# Glossary\n\n## the voice\n\nA voice.\n")
    (config / "sample.md").write_text("The mind answers.\n")
    prompts = PromptLibrary(config, tmp_path / "run", "Denis")
    try:
        prompts.text("sample")
    except ValueError as error:
        assert "the mind" in str(error)
    else:
        raise AssertionError("a prompt using an undefined term was rendered")


def test_a_prompt_using_the_answer_in_its_ordinary_sense_gets_no_definition(tmp_path):
    config = tmp_path / "prompts"
    config.mkdir()
    (config / "glossary.md").write_text("# Glossary\n\n## the answer\n\nThe mind's reasoning.\n")
    (config / "sample.md").write_text("Lead with the answer.\n")
    rendered = PromptLibrary(config, tmp_path / "run", "Denis").text("sample")
    assert rendered == "Lead with the answer.\n"


def test_a_prompt_using_a_component_label_gets_its_definition(tmp_path):
    config = tmp_path / "prompts"
    config.mkdir()
    (config / "glossary.md").write_text(
        "# Glossary\n\n## the voice\n\nThe session that words everything Jarvis speaks.\n"
    )
    (config / "sample.md").write_text("The voice words it.\n")
    rendered = PromptLibrary(config, tmp_path / "run", "Denis").text("sample")
    assert rendered.startswith("# Glossary\n\n## the voice\n\n")


def test_the_worker_prompt_carries_only_the_terms_it_uses(tmp_path):
    rendered = library(tmp_path).text("worker")
    assert "## the owner" in rendered
    assert "## the voice" not in rendered
    assert "## the answer" not in rendered
