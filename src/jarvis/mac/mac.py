from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.config.automation_config import AutomationConfig
from jarvis.contracts.ports.clipboard_port import ClipboardPort
from jarvis.mac.app import App
from jarvis.mac.app_launcher import POLL_S, AppLauncher
from jarvis.mac.apps import CALENDAR, MAIL, REMINDERS, SAFARI, SPOTIFY, TERMINAL
from jarvis.mac.built_app import BuiltApp
from jarvis.mac.caret_typer import CaretTyper
from jarvis.mac.context import MacContext
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mac_tools import MacTools
from jarvis.mac.osa_runner import OsaRunner
from jarvis.tools import SendApproval


class Mac:
    """Jarvis's hands on the Mac: the apps as tools and the Chrome opener.

    `tools` is the `MacTools` of every app switched on; `chrome` is the `ChromeOpener` when
    `chrome` is on, else None. A declared app (`jarvis.mac.apps`) builds itself from one
    `MacContext`; the other apps are built here. The sends of Mail, WhatsApp and Safari take a
    `confirm` code through one `SendApproval`. With any driven app on, `show_app` brings the
    window Jarvis worked in for an app forward.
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
        sets: list[Any] = []
        bundles: dict[str, str] = {}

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

        def declared(app: App):
            if getattr(config, app.switch):
                bundles.update(app.windows)
                sets.append(BuiltApp(app.look_line if safe else app.line, app.tools(context)))

        declared(REMINDERS)
        declared(CALENDAR)
        declared(MAIL)
        if config.music:
            bundles["Music"] = "com.apple.Music"
            from jarvis.mac.music_library import TIMEOUT_S, MusicLibrary
            from jarvis.mac.music_tools import MusicTools
            from jarvis.mac.player_remote import (
                MUSIC_ACT,
                MUSIC_ONLY,
                SETTINGS_MUSIC,
                STATE_MUSIC,
                PlayerRemote,
            )

            player = PlayerRemote(
                context.app("Music", "com.apple.Music"),
                STATE_MUSIC,
                SETTINGS_MUSIC,
                MUSIC_ACT,
                MUSIC_ONLY,
            )
            sets.append(
                MusicTools(
                    player,
                    MusicLibrary(
                        runner,
                        launcher,
                        keeper,
                        TIMEOUT_S,
                        queue_name,
                        queue_file,
                    ),
                )
            )
        declared(SPOTIFY)
        if config.whatsapp:
            bundles["WhatsApp"] = "net.whatsapp.WhatsApp"
            import AppKit
            import ApplicationServices
            import Quartz

            from jarvis.mac.whatsapp_app import WhatsAppApp
            from jarvis.mac.whatsapp_tools import WhatsAppTools

            sets.append(
                WhatsAppTools(
                    WhatsAppApp(ApplicationServices, AppKit, Quartz, clipboard),
                    keeper,
                    approval,
                    readable,
                )
            )
        declared(SAFARI)
        declared(TERMINAL)
        if config.books:
            bundles["Books"] = "com.apple.iBooksX"
            import Foundation
            import Quartz

            from jarvis.mac.book_file import BookFile
            from jarvis.mac.book_notes import ANNOTATION_DIR, BookNotes
            from jarvis.mac.books_library import LIBRARY_DIR, BooksLibrary
            from jarvis.mac.books_tools import BooksTools

            sets.append(
                BooksTools(
                    BooksLibrary(LIBRARY_DIR),
                    BookNotes(ANNOTATION_DIR),
                    BookFile(Foundation),
                    Quartz,
                    readable,
                )
            )
        if config.iwork:
            bundles |= {
                "Pages": "com.apple.iWork.Pages",
                "Keynote": "com.apple.iWork.Keynote",
                "Numbers": "com.apple.iWork.Numbers",
            }
            import Foundation

            from jarvis.mac.iwork_app import IWorkApp
            from jarvis.mac.iwork_content import IWorkContent
            from jarvis.mac.iwork_documents import IWorkDocuments
            from jarvis.mac.iwork_tools import IWorkTools
            from jarvis.mac.keynote_document import KeynoteDocument
            from jarvis.mac.numbers_document import NumbersDocument
            from jarvis.mac.pages_document import PagesDocument

            pages, keynote, numbers = (
                IWorkApp(runner, launcher, name) for name in ("Pages", "Keynote", "Numbers")
            )
            sets.append(
                IWorkTools(
                    IWorkDocuments(
                        {".pages": pages, ".key": keynote, ".numbers": numbers},
                        keeper,
                        Foundation,
                    ),
                    PagesDocument(pages),
                    KeynoteDocument(keynote),
                    NumbersDocument(numbers),
                    IWorkContent(),
                    owner_label,
                    readable,
                    writable,
                )
            )
        self.chrome = None
        if config.chrome:
            import claude_agent_sdk

            from jarvis.mac.chrome_bridge import ChromeBridge
            from jarvis.mac.chrome_opener import BRIDGE_DIR, BUNDLE, READY_S, ChromeOpener

            cli = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"

            self.chrome = ChromeOpener(
                runner,
                launcher,
                keeper,
                BUNDLE,
                POLL_S,
                READY_S,
                sockets=BRIDGE_DIR,
                bridge=ChromeBridge(cli, chrome_env),
            )
        if config.screen:
            import Quartz

            from jarvis.mac.screen_shot import ScreenShot
            from jarvis.mac.screen_tools import ScreenTools
            from jarvis.mac.window_finder import WindowFinder

            sets.append(
                ScreenTools(
                    WindowFinder(keeper, Quartz),
                    ScreenShot(runner, Quartz),
                    typer,
                    owner_label,
                )
            )
        if bundles or context.own_windows:
            from jarvis.mac.app_front import AppFront
            from jarvis.mac.app_front_tools import AppFrontTools

            bundles["Notes"] = "com.apple.Notes"
            sets.append(AppFrontTools(AppFront(runner, bundles, context.own_windows)))
        self.tools = MacTools(sets)

    def summary(self) -> list[str]:
        """Returns the summary line of each tool set switched on, and Chrome's when it is set."""
        lines = self.tools.summary()
        if self.chrome is not None:
            lines.append(
                "- Chrome: his Chrome through the Claude in Chrome extension: tabs, "
                "pages, clicks, forms."
            )
        return lines
