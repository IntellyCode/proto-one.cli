from typing import Annotated

from pydantic import BaseModel, Field

from jarvis.config.paths_config import AbsolutePath
from jarvis.contracts.literals import ModelAlias, PermissionMode, Role

RoleModel = ModelAlias | Annotated[str, Field(pattern=r"^claude-[a-z0-9.-]+$")]


class ClaudeConfig(BaseModel):
    """Claude CLI login directory and the model each role runs on.

    An unset `config_dir` uses the CLI's default login. A relative `config_dir` resolves against the
    project folder. `permissions` is `safe`, the default (no session holds a shell, a file write or
    a tool that changes or sends anything of the owner's; Jarvis's memory, intentions and agents
    work), or `auto` (every tool is served, and System 1 and the agents write in Jarvis's root).
    `request_timeout_s` is the time the CLI waits for the API before it gives up and
    `request_retries` the number of retries it makes; both apply to the responder session.
    `tool_timeout_s` is the time one tool call of System 1 or an agent may run before the call is
    stopped; the CLI's own tools take the same bound. A role's model is `haiku`, `sonnet`, `opus` or
    a full Claude model id such as `claude-sonnet-5`. The `responder` role runs System 1, the
    `summary` role the rolling summary of a handover, the `memory` role the memory pass, the
    `exchange` role the summary of each exchange's tool calls, the `probe` role the usage probe and
    the `interpretation` role the sessions of the experimental interpretation feature.
    Agent sessions run on `AgentsConfig.model`.
    """

    config_dir: AbsolutePath | None
    permissions: PermissionMode = "safe"
    request_timeout_s: float = Field(gt=0)
    request_retries: int = Field(ge=0)
    tool_timeout_s: float = Field(gt=0)
    roles: dict[Role, RoleModel]
