from pathlib import Path

from pydantic import BaseModel, field_validator

from jarvis.config.paths_config import AbsolutePath


class SkillsConfig(BaseModel):
    """The owner's plugin root, which loads beside the plugin bundled with Jarvis.

    `owner_plugin_dir` is the owner's Claude Code plugin root, a directory holding a `skills`
    folder (a folder or a symlink to one) with the owner's skills and the skills the memory pass
    learns. A set value names an existing directory holding `skills`; None selects
    `<data_dir>/plugin`, which `jarvis init` creates.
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
