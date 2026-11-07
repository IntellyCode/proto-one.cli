from pydantic import BaseModel

from jarvis.config.paths_config import AbsolutePath
from jarvis.contracts.literals import ModelAlias, Role


class ClaudeConfig(BaseModel):
    """Claude CLI login directory and the model alias each role runs on.

    An unset `config_dir` uses the CLI's default login. A relative `config_dir` resolves against
    the process working directory.
    """

    config_dir: AbsolutePath | None
    roles: dict[Role, ModelAlias]
