import asyncio
import time
from pathlib import Path

from jarvis.app.claude_md_section import ClaudeMdSection
from jarvis.bus import EventBus
from jarvis.character.character_seeder import CharacterSeeder
from jarvis.character.probe_writer import ProbeWriter
from jarvis.config import JarvisConfig
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.name_aliases import NameAliases
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from jarvis.memory.embedder import Embedder
from jarvis.people.owner_name import OwnerName
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.preset import Preset
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway


class Initializer:
    """The first-install steps of `jarvis init`.

    `run` performs each step in order and returns one line per step: it adds the Jarvis section
    to the owner's `claude_md` file when it is missing; writes `config/personality/core.md` with
    the essay of `preset`; writes the probe set that fits it through `ProbeWriter`; plants the
    preset's aliases of `listen.name` through `NameAliases`; and seeds the character traits from
    the essay through `CharacterSeeder`. A second run with the same preset writes the same files,
    keeps the stored aliases and traits, and asks Claude nothing. `step` names the step in
    progress.
    """

    def __init__(self, config: JarvisConfig, claude_md: Path, preset: Path) -> None:
        self._config = config
        self._claude_md = claude_md
        self._preset = preset
        self.step = "the Jarvis section of CLAUDE.md"

    def claude_md(self) -> str:
        """Adds the Jarvis section to `claude_md` when missing and returns what it did."""
        if ClaudeMdSection().ensure(self._claude_md):
            return f"Added the Jarvis section to {self._claude_md}"
        return f"{self._claude_md} already holds the Jarvis section"

    async def run(self) -> list[str]:
        """Runs every step after the CLAUDE.md step and returns what each did."""
        config = self._config
        paths = config.paths
        self.step = "the character essay core.md"
        preset = Preset(self._preset)
        core_path = paths.config_dir / "personality" / "core.md"
        core_path.parent.mkdir(parents=True, exist_ok=True)
        core_path.write_text(preset.essay)
        lines = [f"Wrote {core_path} from {self._preset}"]
        bus = EventBus(asyncio.get_running_loop())
        memory = MemoryStore(config, bus, Embedder(config.memory.embed_model, paths.models_dir))
        await memory.open()
        try:
            owner = OwnerName(memory.persons)
            await owner.load()
            name = config.listen.name
            prompts = PromptLibrary(
                paths.config_dir / "prompts", paths.data_dir / "run", owner, name
            )
            gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
            core = CoreCharacter(core_path, owner, name)
            self.step = "the probe set probes.yaml"
            probes = ProbeWriter(gateway, prompts, core, config)
            written = await probes.write()
            lines.append(
                f"Wrote {probes.path}" if written else f"{probes.path} already fits core.md"
            )
            self.step = "the name aliases"
            guard = AliasGuard(config.lexicon, OrdinaryWords(paths.models_dir), name)
            planted = await NameAliases(memory, guard, name).plant(preset.aliases)
            lines.append(f"Aliases of {name}: {'; '.join(planted)}")
            self.step = "the character traits"
            version = await CharacterSeeder(
                memory, gateway, prompts, core, owner, config, time.time
            ).seed()
            lines.append(
                "The character traits already fit core.md"
                if version is None
                else f"Seeded the character traits from core.md as {version.version_id}"
            )
        finally:
            await memory.close()
        return lines
