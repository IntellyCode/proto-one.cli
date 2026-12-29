from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any

from jarvis.contracts.ports.clipboard_port import ClipboardPort
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.caret_typer import CaretTyper
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_runner import OsaRunner
from jarvis.mac.scripted_app import ScriptedApp
from jarvis.tools import SendApproval


@dataclass
class MacContext:
    """What the apps are built from.

    Attributes:
        runner: Runs scripts and commands.
        launcher: Starts apps in the background.
        keeper: Gives the front back.
        approval: The two-step check of the sends.
        readable: Returns None for a readable path, else why it is closed.
        writable: The same for a path to write.
        parse: Returns the epoch seconds of a local ISO date-time.
        local: Returns epoch seconds as a local datetime.
        owner: What the owner is called in replies.
        queue_name: The playlist that plays albums.
        queue_file: The file that holds its persistent id.
        typer: Types into the field in front.
        clipboard: The clipboard.
        safe: `claude.permissions: safe` holds, so the apps do only what looks.
        mail_addresses: Returns the owner's own mail addresses; Mail sets it when it is built.
        own_windows: Name to the call that raises the window Jarvis worked in, for `show_app`;
            an app adds its own.
    """

    runner: OsaRunner
    launcher: AppLauncher
    keeper: FocusKeeper
    approval: SendApproval
    readable: Callable[[str], str | None]
    writable: Callable[[str], str | None]
    parse: Callable[[str], float]
    local: Callable[[float], datetime]
    owner: str
    queue_name: str
    queue_file: Path
    typer: CaretTyper | None
    clipboard: ClipboardPort | None
    safe: bool = False
    mail_addresses: Callable[[], Awaitable[set[str]]] | None = None
    own_windows: dict[str, Callable[[], Awaitable[None]]] = field(default_factory=dict)

    async def addresses(self) -> set[str]:
        """Returns the owner's own mail addresses, none while Mail is off."""
        return set() if self.mail_addresses is None else await self.mail_addresses()

    def app(self, name: str, bundle: str) -> ScriptedApp:
        """Returns the app `name` with bundle id `bundle`, to run scripts against."""
        return ScriptedApp(name, bundle, self.runner, self.launcher, self.keeper)

    @cached_property
    def event_store(self) -> Any:
        """The one `EventStore` of Calendar and Reminders, built at first use."""
        from jarvis.mac.event_store import EventStore

        return EventStore()
