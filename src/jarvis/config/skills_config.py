from pathlib import Path

from pydantic import BaseModel, NonNegativeInt, PositiveFloat, PositiveInt, field_validator

from jarvis.config.paths_config import AbsolutePath


class SkillsConfig(BaseModel):
    """The skill pass's settings, the skill menu's length and the owner's plugin root.

    The pass reads the tasks finished in the last `window_days` days, at most `max_tasks` of
    them, newest first. A new skill rests on at least `min_tasks` open tasks started on at least
    `min_days` different days. One pass writes at most `max_new` new skills and `max_revisions`
    revisions and escalates at most `max_escalations` items.
    `menu_max` is the number of skills a session prompt lists, and `budget_usd` caps the pass's
    session cost.
    `owner_plugin_dir` is the owner's Claude Code plugin root, an existing directory holding a
    `skills` folder; every worker session loads the plugin, and its `skills` folder is the
    owner's skills. The owner fills the root himself: `skills` (a folder or a symlink to one) and
    any other plugin parts, with `.claude-plugin/plugin.json` optional. None leaves the owner's
    skill list empty and loads no plugin.
    """

    window_days: PositiveInt
    max_tasks: PositiveInt
    min_tasks: PositiveInt
    min_days: PositiveInt
    max_new: PositiveInt
    max_revisions: PositiveInt
    max_escalations: NonNegativeInt
    menu_max: PositiveInt
    budget_usd: PositiveFloat
    owner_plugin_dir: AbsolutePath | None = None

    @field_validator("owner_plugin_dir")
    @classmethod
    def _plugin_dir_holds_skills(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "skills").is_dir():
            raise ValueError(
                f"skills.owner_plugin_dir {value} is not a directory holding a skills folder"
            )
        return value
