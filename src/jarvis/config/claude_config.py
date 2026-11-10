from pydantic import BaseModel

from jarvis.config.paths_config import AbsolutePath
from jarvis.contracts.literals import ModelAlias, PermissionMode, Role


class ClaudeConfig(BaseModel):
    """Claude CLI login directory and the model alias each role runs on.

    An unset `config_dir` uses the CLI's default login. A relative `config_dir` resolves against
    the process working directory. `permissions` is `safe` (every session read-only), the
    default, or `auto` (worker sessions open with project settings, auto permission mode and
    write tools).
    """

    config_dir: AbsolutePath | None
    permissions: PermissionMode = "safe"
    roles: dict[Role, ModelAlias]
