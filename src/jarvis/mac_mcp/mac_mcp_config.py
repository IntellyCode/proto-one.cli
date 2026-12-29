from pathlib import Path
from typing import Any, Self

from pydantic import field_validator, model_validator

from jarvis.config.automation_config import AutomationConfig
from jarvis.config.settings_model import SettingsModel

AUTOMATION = {name: name not in ("chrome", "screen") for name in AutomationConfig.model_fields}
DENY = [
    "~/.ssh/**",
    "~/.aws/**",
    "~/.gnupg/**",
    "~/Library/Keychains/**",
    "**/.env",
    "**/.env.*",
    "~/.netrc",
    "~/.config/gh/**",
    "~/.docker/config.json",
    "~/.zshrc",
    "~/.bashrc",
    "~/.bash_profile",
    "~/.zprofile",
]


class MacMcpConfig(SettingsModel):
    """The settings of the standalone Mac tool server, read from one YAML file.

    `owner` names the person the tools act for. `timezone` is an IANA name, or None for the
    Mac's zone. `read_folders` hold what the tools read, `write_folders` what they write, and
    `deny` the path patterns that stay closed; `~` expands in each. `data_dir` holds the
    server's own files. `automation` is the `automation` block of Jarvis's configuration; every
    app is on except Chrome and the screen tools, and a file names only the switches it changes.
    """

    owner: str = "the owner"
    timezone: str | None = None
    read_folders: list[Path] = [Path.home()]
    write_folders: list[Path] = []
    deny: list[str] = DENY
    data_dir: Path = Path.home() / ".local/share/jarvis-mac-mcp"
    automation: AutomationConfig

    @model_validator(mode="before")
    @classmethod
    def _defaults(cls, values: dict[str, Any]) -> dict[str, Any]:
        given = values.get("automation") or {}
        if isinstance(given, dict):
            given = {**AUTOMATION, **given}
        return {**values, "automation": given}

    @field_validator("read_folders", "write_folders", "data_dir")
    @classmethod
    def _expand(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [item.expanduser() for item in value]
        return value.expanduser()

    @classmethod
    def load(cls, path: Path | None) -> Self:
        """Returns the configuration in the YAML file `path`, or the defaults for None.

        Raises:
            ConfigError: As `SettingsModel.from_files`.
        """
        return cls.from_files(*([] if path is None else [path]))
