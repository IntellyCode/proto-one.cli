from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from jarvis.config.automation_config import AutomationConfig
from jarvis.contracts.ports.clipboard_port import ClipboardPort
from jarvis.mac import chrome
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.apps import APPS
from jarvis.mac.caret_typer import CaretTyper
from jarvis.mac.context import MacContext
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_runner import OsaRunner
from jarvis.tools import SendApproval, Tool

NOTES = {"Notes": "com.apple.Notes"}
"""What `show_app` serves beside the apps Jarvis drives."""


class Mac:
    """Jarvis's hands on the Mac: the apps as tools and the Chrome opener.

    Each app of `jarvis.mac.apps` switched on in `config` builds its tools from one
    `MacContext`, in the order of `APPS`. The sends of Mail, WhatsApp and Safari take a
    `confirm` code through one `SendApproval`. With any driven app on, `show_app` brings the
    window Jarvis worked in for an app forward. `chrome` is the `ChromeOpener` when `chrome`
    is on, else None.
    """

    def __init__(
        self,
        config: AutomationConfig,
        owner_label: str,
        parse: Callable[[str], float],
        local: Callable[[float], datetime],
        queue_name: str,
        queue_file: Path,
        readable: Callable[[str], str | None],
        writable: Callable[[str], str | None],
        chrome_env: Mapping[str, str],
        typer: CaretTyper | None,
        clipboard: ClipboardPort | None,
        safe: bool = False,
    ):
        """Builds the apps `config` switches on.

        Args:
            config: The `automation` switches.
            owner_label: What the owner is called in replies.
            parse: Returns the epoch seconds of a local ISO date-time.
            local: Returns epoch seconds as a local datetime.
            queue_name: The playlist that plays albums.
            queue_file: The file that holds its persistent id.
            readable: Returns None for a readable path, else why it is closed; asked for every
                attachment, book and document read.
            writable: The same for every file written, saved, exported or moved to the Trash.
            chrome_env: The environment the Chrome bridge adds to the bundled CLI's process.
            typer: Types into the field in front; `mail` and `screen` need it.
            clipboard: The clipboard; `whatsapp` needs it.
            safe: `claude.permissions: safe` holds, so the apps say and do only what looks.
        """
        approval = SendApproval()
        runner = OsaRunner()
        launcher = AppLauncher(runner)
        keeper = FocusKeeper(runner)
        context = MacContext(
            runner=runner,
            launcher=launcher,
            keeper=keeper,
            approval=approval,
            readable=readable,
            writable=writable,
            parse=parse,
            local=local,
            owner=owner_label,
            queue_name=queue_name,
            queue_file=queue_file,
            typer=typer,
            clipboard=clipboard,
            safe=safe,
        )

        self._tools: list[Tool] = []
        self._lines: list[str] = []
        bundles: dict[str, str] = {}
        for app in APPS:
            if getattr(config, app.switch):
                bundles.update(app.windows)
                self._tools += app.tools(context)
                self._lines.append(app.look_line if safe else app.line)
        if bundles or context.own_windows:
            from jarvis.mac.app_front import AppFront
            from jarvis.mac.app_front_tools import LINE, AppFrontTools

            front = AppFront(runner, bundles | NOTES, context.own_windows)
            self._tools += AppFrontTools(front).tools()
            self._lines.append(LINE)
        self.chrome = None
        if config.chrome:
            self.chrome = chrome.chrome_opener(runner, launcher, keeper, chrome_env)
            self._lines.append(chrome.LINE)

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the tools of every app switched on."""
        return list(self._tools)

    def summary(self) -> list[str]:
        """Returns the line of each app switched on, in order, as a `- ` bullet."""
        return [f"- {line}" for line in self._lines]
