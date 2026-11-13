import re
from pathlib import Path

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.config import JarvisConfig
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import PromptLibrary
from tests.fakes.owner import owner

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

    async def core(self) -> list:
        return []

    async def by_kind(self, kinds: list[str]) -> list:
        return []


class _Personality:
    """The parts of the personality that the responder session prompt reads."""

    def __init__(self, core: Path) -> None:
        self.core = CoreCharacter(core)
        self.character = _EmptySession()
        self.self_model = _EmptySession()


def library(tmp_path: Path) -> PromptLibrary:
    return PromptLibrary(PROMPTS, tmp_path / "run", owner())


def responder_context(config: JarvisConfig, tmp_path: Path) -> ContextAssembler:
    paths = config.paths.model_copy(
        update={"data_dir": tmp_path / "data", "config_dir": PROMPTS.parent}
    )
    changed = config.model_copy(update={"paths": paths})
    prompts = PromptLibrary(PROMPTS, tmp_path / "run", owner())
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
        None,
        owner(),
        changed,
        present=dict,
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
