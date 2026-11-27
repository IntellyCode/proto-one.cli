from typing import Annotated

from pydantic import BaseModel, Field

from jarvis.config.paths_config import AbsolutePath
from jarvis.contracts.literals import ModelAlias, PermissionMode, Role

RoleModel = ModelAlias | Annotated[str, Field(pattern=r"^claude-[a-z0-9.-]+$")]


class ClaudeConfig(BaseModel):
    """Claude CLI login directory and the model each role runs on.

    An unset `config_dir` uses the CLI's default login. A relative `config_dir` resolves against the
    project folder. `permissions` is `safe` (every session read-only), the default, or `auto`
    (System 1's session opens in auto permission mode with the write tools over
    Jarvis's root). `request_timeout_s` is the time the CLI waits for the API before it
    gives up and `request_retries` the number of retries it makes; both apply to the responder
    session. A role's model is `haiku`, `sonnet`, `opus` or a full Claude model id such as
    `claude-sonnet-5`. The `responder` role runs System 1, the `summary` role the rolling summary of
    a handover, the `memory` role the memory pass and the `probe` role the usage
    probe. Agent sessions run on `AgentsConfig.model`.
    """

    config_dir: AbsolutePath | None
    permissions: PermissionMode = "safe"
    request_timeout_s: float = Field(gt=0)
    request_retries: int = Field(ge=0)
    roles: dict[Role, RoleModel]
