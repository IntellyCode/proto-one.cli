from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import BaseModel, field_validator, model_validator

from jarvis.config.automation_config import AutomationConfig

AUTOMATION = {
    "chrome": False,
    "chrome_bundle": "com.google.Chrome",
    "chrome_ready_s": 20.0,
    "calendar": True,
    "eventkit_timeout_s": 10.0,
    "mail": True,
    "mail_timeout_s": 480.0,
    "mail_guard": 40000,
    "mail_search_days": 90,
    "mail_search_box_s": 15.0,
    "music": True,
    "spotify": True,
    "safari": True,
    "whatsapp": True,
    "books": True,
    "books_guard": 40000,
    "books_download_s": 120.0,
    "iwork": True,
    "iwork_guard": 40000,
    "iwork_timeout_s": 120.0,
    "screen": False,
    "terminal": True,
    "terminal_read_chars": 20000,
    "osa_timeout_s": 15.0,
    "library_timeout_s": 60.0,
    "poll_s": 0.25,
}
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


class MacMcpConfig(BaseModel):
    """The settings of the standalone Mac tool server, read from one YAML file.

    `owner` names the person the tools act for. `timezone` is an IANA name, or None for the
    Mac's zone. `read_folders` hold what the tools read, `write_folders` what they write, and
    `deny` the path patterns that stay closed; `~` expands in each. `data_dir` holds the
    server's own files. `automation` is the `automation` block of Jarvis's configuration; a
    file names only the keys it changes from the defaults, which switch every app on except
    Chrome and the screen tools.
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
        return {**values, "automation": {**AUTOMATION, **values.get("automation", {})}}

    @field_validator("read_folders", "write_folders", "data_dir")
    @classmethod
    def _expand(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [item.expanduser() for item in value]
        return value.expanduser()

    @classmethod
    def load(cls, path: Path | None) -> Self:
        """Returns the configuration in the YAML file `path`, or the defaults for None."""
        values = {} if path is None else yaml.safe_load(path.read_text()) or {}
        return cls(**values)
