from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import BaseModel, Field, model_validator

from jarvis.config.access_config import AccessConfig
from jarvis.config.agents_config import AgentsConfig
from jarvis.config.audio_config import AudioConfig
from jarvis.config.automation_config import AutomationConfig
from jarvis.config.budget_config import BudgetConfig
from jarvis.config.claude_config import ClaudeConfig
from jarvis.config.lexicon_config import LexiconConfig
from jarvis.config.listen_config import ListenConfig
from jarvis.config.logging_config import LoggingConfig
from jarvis.config.memory_config import MemoryConfig
from jarvis.config.memory_file_config import MemoryFileConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.config.personality_config import PersonalityConfig
from jarvis.config.reflex_config import ReflexConfig
from jarvis.config.responder_config import ResponderConfig
from jarvis.config.sessions_config import SessionsConfig
from jarvis.config.skills_config import SkillsConfig
from jarvis.config.speech_config import SpeechConfig
from jarvis.config.time_config import TimeConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.config.turns_config import TurnsConfig
from jarvis.config.ui_config import UiConfig
from jarvis.config.usage_config import UsageConfig


class JarvisConfig(BaseModel):
    """The complete Jarvis configuration, one section per component."""

    paths: PathsConfig
    access: AccessConfig
    claude: ClaudeConfig
    audio: AudioConfig
    listen: ListenConfig
    tts: TtsConfig
    speech: SpeechConfig
    turns: TurnsConfig
    reflex: ReflexConfig
    responder: ResponderConfig
    automation: AutomationConfig
    memory: MemoryConfig
    memory_file: MemoryFileConfig
    lexicon: LexiconConfig
    skills: SkillsConfig
    personality: PersonalityConfig = Field(default_factory=PersonalityConfig)
    sessions: SessionsConfig = Field(default_factory=SessionsConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    budget: BudgetConfig
    usage: UsageConfig
    ui: UiConfig
    time: TimeConfig
    logging: LoggingConfig

    @model_validator(mode="after")
    def _plugin_outside_data(self) -> Self:
        plugin_dir, data_dir = self.skills.owner_plugin_dir, self.paths.data_dir
        if plugin_dir is not None and (
            plugin_dir.is_relative_to(data_dir) or data_dir.is_relative_to(plugin_dir)
        ):
            raise ValueError(
                f"skills.owner_plugin_dir {plugin_dir} and paths.data_dir {data_dir} must be "
                "separate folders; the owner's plugin lives outside paths.data_dir"
            )
        return self

    @property
    def owner_plugin_dir(self) -> Path:
        """The owner's plugin root: `skills.owner_plugin_dir`, else `<data_dir>/plugin`."""
        return self.skills.owner_plugin_dir or self.paths.data_dir / "plugin"

    @property
    def owner_skills_dir(self) -> Path:
        """The `skills` folder of the owner's plugin, where the reflector writes skills."""
        return self.owner_plugin_dir / "skills"

    @classmethod
    def load(cls, path: Path, override: Path | None = None) -> Self:
        """Loads the configuration from a YAML defaults file and an optional override file.

        Mappings in the override file merge into the defaults key by key; every other value in
        the override replaces the default. Every configured path resolves to an absolute path
        against the project folder.

        Args:
            path: The defaults file, `config/jarvis.yaml`.
            override: A YAML file holding only the values that differ from the defaults. An
                empty file, or one holding only comments, overrides nothing. A section whose
                entries are all comments keeps its defaults.

        Returns:
            The validated configuration.

        Raises:
            ValueError: The override file holds something other than a mapping.
        """
        data = yaml.safe_load(path.read_text())
        if override is not None:
            loaded = yaml.safe_load(override.read_text()) or {}
            if not isinstance(loaded, dict):
                raise ValueError(
                    f"{override} holds a {type(loaded).__name__}; an override file holds a "
                    "mapping of settings."
                )
            data = _merge(data, loaded)
        return cls.model_validate(data)


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if value is None and isinstance(merged.get(key), dict):
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


