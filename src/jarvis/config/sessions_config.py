from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

type HomePath = Annotated[Path, AfterValidator(lambda path: path.expanduser().resolve())]


class SessionsConfig(BaseModel):
    """The bridge to the owner's own Claude Code sessions.

    `registry_dir` holds one `<pid>.json` file per live session and `projects_dir` holds their
    transcripts. The watcher and a sent message poll the registry every `poll_s` seconds, and a sent
    message watches the receiver's status for `start_wait_s` seconds.
    """

    model_config = ConfigDict(validate_default=True)

    enabled: bool = False
    registry_dir: HomePath = Path("~/.claude/sessions")
    projects_dir: HomePath = Path("~/.claude/projects")
    poll_s: float = Field(default=1.0, gt=0)
    start_wait_s: float = Field(default=3.0, gt=0)
