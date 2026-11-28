from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

type HomePath = Annotated[Path, AfterValidator(lambda path: path.expanduser().resolve())]


class SessionsConfig(BaseModel):
    """The bridge to the owner's own Claude Code sessions.

    `registry_dir` holds one `<pid>.json` file per live session and `projects_dir` holds their
    transcripts (`claude.config_dir`, when set, supplies `<config_dir>/projects` in its place).
    The watcher polls the registry when the directory changes, after `debounce_s` seconds of
    quiet, and every `resync_s` seconds. A sent message polls the registry every `poll_s`
    seconds and watches the receiver's status for `start_wait_s` seconds.
    A turn end that arrives while the status is busy waits `idle_grace_s` seconds for the idle
    flip before the watcher reports a reply with background work.
    `read_max` caps the messages one `read_session` call returns. A message System 1 sends on
    its own initiative waits up to `approval_s` seconds for the owner's yes.
    """

    model_config = ConfigDict(validate_default=True)

    enabled: bool = False
    registry_dir: HomePath = Path("~/.claude/sessions")
    projects_dir: HomePath = Path("~/.claude/projects")
    poll_s: float = Field(default=1.0, gt=0)
    resync_s: float = Field(default=60.0, gt=0)
    debounce_s: float = Field(default=0.2, gt=0)
    start_wait_s: float = Field(default=3.0, gt=0)
    idle_grace_s: float = Field(default=2.0, gt=0)
    read_max: int = Field(default=10, ge=1)
    approval_s: float = Field(default=600.0, gt=0)
