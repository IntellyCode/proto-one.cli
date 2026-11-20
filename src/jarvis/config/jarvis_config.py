from pathlib import Path
from typing import Any, Self

import yaml
from loguru import logger
from pydantic import BaseModel, Field, model_validator

from jarvis.config.access_config import AccessConfig
from jarvis.config.audio_config import AudioConfig
from jarvis.config.automation_config import AutomationConfig
from jarvis.config.budget_config import BudgetConfig
from jarvis.config.character_config import CharacterConfig
from jarvis.config.claude_config import ClaudeConfig
from jarvis.config.findings_config import FindingsConfig
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.config.lessons_config import LessonsConfig
from jarvis.config.lexicon_config import LexiconConfig
from jarvis.config.listen_config import ListenConfig
from jarvis.config.logging_config import LoggingConfig
from jarvis.config.memory_config import MemoryConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.config.people_config import PeopleConfig
from jarvis.config.reflection_config import ReflectionConfig
from jarvis.config.responder_config import ResponderConfig
from jarvis.config.sessions_config import SessionsConfig
from jarvis.config.show_config import ShowConfig
from jarvis.config.skills_config import SkillsConfig
from jarvis.config.sleep_config import SleepConfig
from jarvis.config.time_config import TimeConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.config.turns_config import TurnsConfig
from jarvis.config.ui_config import UiConfig
from jarvis.config.usage_config import UsageConfig
from jarvis.config.vision_config import VisionConfig
from jarvis.config.workers_config import WorkersConfig


class JarvisConfig(BaseModel):
    """The complete Jarvis configuration, one section per component."""

    paths: PathsConfig
    access: AccessConfig
    claude: ClaudeConfig
    audio: AudioConfig
    listen: ListenConfig
    tts: TtsConfig
    people: PeopleConfig
    vision: VisionConfig
    turns: TurnsConfig
    responder: ResponderConfig
    reflection: ReflectionConfig
    findings: FindingsConfig
    workers: WorkersConfig
    automation: AutomationConfig
    show: ShowConfig
    memory: MemoryConfig
    sleep: SleepConfig
    lexicon: LexiconConfig
    character: CharacterConfig
    lessons: LessonsConfig
    skills: SkillsConfig
    sessions: SessionsConfig = Field(default_factory=SessionsConfig)
    heartbeat: HeartbeatConfig
    budget: BudgetConfig
    usage: UsageConfig
    ui: UiConfig
    time: TimeConfig
    logging: LoggingConfig

    @model_validator(mode="before")
    @classmethod
    def _adopt_old_keys(cls, data: Any) -> Any:
        return _adopt_old_keys(data) if isinstance(data, dict) else data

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

    @classmethod
    def load(cls, path: Path, override: Path | None = None) -> Self:
        """Loads the configuration from a YAML defaults file and an optional override file.

        Mappings in the override file merge into the defaults key by key; every other value in
        the override replaces the default. Every configured path resolves to an absolute path
        against the process working directory.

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
        data = _adopt_old_keys(yaml.safe_load(path.read_text()))
        if override is not None:
            loaded = yaml.safe_load(override.read_text()) or {}
            if not isinstance(loaded, dict):
                raise ValueError(
                    f"{override} holds a {type(loaded).__name__}; an override file holds a "
                    "mapping of settings."
                )
            data = _merge(data, _adopt_old_keys(loaded))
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


def _adopt_old_keys(data: dict[str, Any]) -> dict[str, Any]:
    """Maps the `worker_types:` block and `workers.plugin_dir` onto `skills:`."""
    workers = data.get("workers")
    old_dir = workers.get("plugin_dir") if isinstance(workers, dict) else None
    old_block = data.get("worker_types")
    if old_block is None and old_dir is None:
        return data
    data = {k: v for k, v in data.items() if k != "worker_types"}
    skills = dict(data.get("skills") or {})
    if old_block is not None:
        if skills:
            raise ValueError("`worker_types` and `skills` are both set; the block is `skills`")
        skills = dict(old_block)
        logger.info("config: `worker_types` is read as `skills`")
    if old_dir is not None:
        if skills.get("owner_plugin_dir") is not None:
            raise ValueError(
                "`workers.plugin_dir` and `skills.owner_plugin_dir` are both set; "
                "the key is `skills.owner_plugin_dir`"
            )
        skills["owner_plugin_dir"] = old_dir
        data["workers"] = {k: v for k, v in workers.items() if k != "plugin_dir"}
        logger.info("config: `workers.plugin_dir` is read as `skills.owner_plugin_dir`")
    data["skills"] = skills
    return data
