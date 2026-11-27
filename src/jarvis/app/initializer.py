from collections.abc import Awaitable, Callable
from pathlib import Path

from jarvis.app.claude_md_section import ClaudeMdSection
from jarvis.app.data_folder import DataFolder
from jarvis.app.mac_permissions import MacPermissions
from jarvis.app.model_fetcher import ModelFetcher
from jarvis.config import JarvisConfig
from jarvis.personality.preset import Preset

BUNDLED_SKILLS = ("landau-thinking", "skill-template")


class Initializer:
    """The steps of `jarvis init`, the first-install and the upgrade path; a second run is a no-op.

    `claude_md` reports the Jarvis section of the owner's `claude_md` file: a file that holds it is
    reported as it is; otherwise `consent` receives the question "May I add a short section to
    <path> so your Claude Code sessions know Jarvis can message them?" and returns whether to add
    it, and a `consent` of None skips the section and names the flag `--claude-md-section`.
    `run` performs the remaining steps in order and returns one line per step: it creates the
    missing folders of `DataFolder`; backs up the database and memory files of an earlier Jarvis
    into `data/backups/pre-lean-<stamp>/` once; reports the owner's name stored in that database;
    writes `config/personality/core.md` with the essay of `preset` when its text differs; writes
    `MEMORY.md` from the old database through `seed`, a coroutine function that returns whether the
    file was written, when the file is absent; lists the models missing for the configuration, the
    bundled plugin at `plugin` when a skill or the manifest is missing, and the macOS permissions
    `permissions` reports as not granted; and names the next command. The last two lines say
    whether anything changed. `step` names the step in progress.
    """

    def __init__(
        self,
        config: JarvisConfig,
        claude_md: Path,
        preset: Path,
        plugin: Path,
        permissions: MacPermissions,
        seed: Callable[[], Awaitable[bool]],
    ) -> None:
        self._config = config
        self._claude_md = claude_md
        self._preset = preset
        self._plugin = plugin
        self._permissions = permissions
        self._seed = seed
        self._data = DataFolder(config)
        self._fetcher = ModelFetcher(config)
        self._changed = False
        self.step = "the Jarvis section of CLAUDE.md"

    def claude_md(self, consent: Callable[[str], bool] | None) -> str:
        """Adds the Jarvis section when it is missing and `consent` agrees; reports the outcome."""
        section = ClaudeMdSection()
        if section.present(self._claude_md):
            return f"{self._claude_md} already holds the Jarvis section"
        question = (
            f"May I add a short section to {self._claude_md} so your Claude Code sessions "
            "know Jarvis can message them?"
        )
        if consent is not None and consent(question):
            section.ensure(self._claude_md)
            self._changed = True
            return f"Added the Jarvis section to {self._claude_md}"
        return (
            f"Skipped the Jarvis section of {self._claude_md}; "
            "`uv run jarvis init --claude-md-section` adds it"
        )

    async def run(self) -> list[str]:
        """Runs every step after the CLAUDE.md step and returns what each did."""
        lines = [self._folders(), *self._backup(), self._owner(), self._core()]
        self.step = "the memory file MEMORY.md"
        lines.append(await self._memory())
        self.step = "the checks"
        missing = [name for name in self._fetcher.required() if not self._fetcher.present(name)]
        lines += [self._models(missing), self._skills(), self._macos()]
        lines.append("Init finished." if self._changed else "Nothing changed.")
        lines.append(
            "Next: run `uv run jarvis fetch-models`, then `uv run jarvis`."
            if missing
            else "Next: run `uv run jarvis`."
        )
        return lines

    def _folders(self) -> str:
        self.step = "the folders"
        created = self._data.create()
        if not created:
            return "Folders present: data, backups, memory and the owner's plugin"
        self._changed = True
        return "Created " + ", ".join(str(folder) for folder in created)

    def _backup(self) -> list[str]:
        self.step = "the backup of the earlier database"
        if self._data.backup_pending():
            self._changed = True
            return [f"Backed up the database and memory files to {self._data.backup()}"]
        if self._data.backups():
            return [f"Backup present at {self._data.backups()[0]}"]
        return ["No earlier database; nothing to back up"]

    def _owner(self) -> str:
        self.step = "the owner's name"
        if not self._data.has_database():
            return "No stored name; tell Jarvis your name and he keeps it"
        name = self._data.owner_name()
        if name is None:
            return "The database holds no owner's name; Jarvis asks for it at the first start"
        return f"The database keeps the owner's name, {name}"

    def _core(self) -> str:
        self.step = "the character essay core.md"
        essay = Preset(self._preset).essay
        core = self._config.paths.config_dir / "personality" / "core.md"
        if core.is_file() and core.read_text() == essay:
            return f"{core} matches {self._preset}"
        core.parent.mkdir(parents=True, exist_ok=True)
        core.write_text(essay)
        self._changed = True
        return f"Wrote {core} from {self._preset}"

    async def _memory(self) -> str:
        memory = self._config.paths.data_dir / "memory" / "MEMORY.md"
        if not self._data.seed_pending():
            return (
                f"{memory} present; left as it is"
                if memory.is_file()
                else "No earlier database; no memory to seed"
            )
        if await self._seed():
            self._changed = True
            return f"Wrote {memory} from the old memories in the database"
        return "The memory seed failed; run `uv run jarvis memory-seed` once Claude is logged in"

    def _models(self, missing: list[str]) -> str:
        if not missing:
            return "Models present: " + ", ".join(self._fetcher.required())
        return (
            f"Models missing: {', '.join(missing)}; `uv run jarvis fetch-models --list` shows "
            "where each lands"
        )

    def _skills(self) -> str:
        absent = [
            str(path)
            for path in (
                self._plugin / ".claude-plugin" / "plugin.json",
                *(self._plugin / "skills" / name / "SKILL.md" for name in BUNDLED_SKILLS),
            )
            if not path.is_file()
        ]
        if absent:
            missing = ", ".join(absent)
            return f"Bundled plugin incomplete: {missing} missing; run `git checkout plugin`"
        return f"Bundled plugin present at {self._plugin}: {', '.join(BUNDLED_SKILLS)}"

    def _macos(self) -> str:
        granted = self._permissions.check()
        missing = [name for name, ok in granted.items() if not ok]
        if not granted:
            line = "No macOS permission is needed by the switched-on features"
        elif not missing:
            line = "macOS permissions granted: " + ", ".join(granted)
        else:
            line = (
                f"macOS permissions not yet granted to this terminal: {', '.join(missing)}; "
                "each feature asks when first used"
            )
        apps = self._permissions.automation_apps()
        if apps:
            line += f"; Automation asks at the first use of {', '.join(apps)}"
        return line
