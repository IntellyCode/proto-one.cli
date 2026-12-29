from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

type HomePath = Annotated[Path, AfterValidator(lambda path: path.expanduser().resolve())]


class SessionsConfig(BaseModel):
    """The bridge to the owner's own Claude Code sessions.

    `registry_dir` holds one `<pid>.json` file per live session and `projects_dir` holds their
    transcripts (`claude.config_dir`, when set, supplies `<config_dir>/projects` in its place).
    """

    model_config = ConfigDict(validate_default=True)

    enabled: bool = False
    registry_dir: HomePath = Path("~/.claude/sessions")
    projects_dir: HomePath = Path("~/.claude/projects")
