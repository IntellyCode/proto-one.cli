from pathlib import Path

from pydantic import BaseModel, field_validator

from jarvis.config.paths_config import AbsolutePath


class SkillsConfig(BaseModel):
    """The owner's plugin root.

    `owner_plugin_dir` is the owner's Claude Code plugin root, an existing directory holding a
    `skills` folder, which holds the owner's skills. The owner fills the root himself: `skills` (a
    folder or a symlink to one) and any other plugin parts, with `.claude-plugin/plugin.json`
    optional. None leaves the owner's skill list empty and loads no plugin.
    """

    owner_plugin_dir: AbsolutePath | None = None

    @field_validator("owner_plugin_dir")
    @classmethod
    def _plugin_dir_holds_skills(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "skills").is_dir():
            raise ValueError(
                f"skills.owner_plugin_dir {value} is not a directory holding a skills folder"
            )
        return value
