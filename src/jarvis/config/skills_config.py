from pathlib import Path

from pydantic import BaseModel, PositiveInt, field_validator

from jarvis.config.paths_config import AbsolutePath


class SkillsConfig(BaseModel):
    """The skill menu's length and the owner's plugin root.

    `menu_max` is the number of skills a session prompt lists.
    `owner_plugin_dir` is the owner's Claude Code plugin root, an existing directory holding a
    `skills` folder; every worker session loads the plugin, and its `skills` folder is the
    owner's skills. The owner fills the root himself: `skills` (a folder or a symlink to one) and
    any other plugin parts, with `.claude-plugin/plugin.json` optional. None leaves the owner's
    skill list empty and loads no plugin.
    """

    menu_max: PositiveInt
    owner_plugin_dir: AbsolutePath | None = None

    @field_validator("owner_plugin_dir")
    @classmethod
    def _plugin_dir_holds_skills(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "skills").is_dir():
            raise ValueError(
                f"skills.owner_plugin_dir {value} is not a directory holding a skills folder"
            )
        return value
