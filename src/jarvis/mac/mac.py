from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mac_tools import MacTools
from jarvis.mac.osa_runner import OsaRunner
from jarvis.mac.send_approval import SendApproval


class Mac:
    """Jarvis's hands on the Mac: the app classes, the Chrome opener and the tools.

    `tools` is the `MacTools`; `chrome` is the `ChromeOpener` when `chrome` is on, else None;
    `typer` is the `TextTyper` when `mail` or `screen` is on, else None. `summary()` returns one
    line per tool set switched on, and Chrome's line while `chrome` is set.
    The app classes of the areas switched off stay unbuilt, which keeps EventKit unloaded.
    The sends of Mail, WhatsApp and Safari take a `confirm` code through one `SendApproval`: a
    call without it answers the preview and a code, a call with it sends; every other tool runs
    at once. `queue_name` and `queue_file` name the
    playlist that plays albums and the file that holds its persistent id. With `screen`, the
    screen tools join the sets; a look runs while `absence` returns an empty string. Mail alerts
    of the calendar go to the addresses of Mail's accounts, read through
    the Mail reader while `mail` is on. `readable` returns None for a readable path and the
    policy's reason for any other; `mail_draft_open` and `whatsapp_send_file` ask it
    for each attachment, and the Books tools for every database and book file they open.
    `writable` returns None for a path inside the write folders and the policy's reason
    for any other; the iWork tools
    ask it for every document they create, change, save, export to or move to the Trash,
    `mail_read` for the folder it saves attachments into, and
    With any driven app on, `show_app` brings the window Jarvis worked in for an app forward.
    `task` names the caller of the running tool call. `end(task_id)` stops the slideshow that
    caller left running. `chrome_env` is the environment the Chrome bridge adds to the bundled
    CLI's process (the CLI's config folder, when set).
    """

    def __init__(
        self,
        config: AutomationConfig,
        owner_label: str,
        parse: Callable[[str], float],
        local: Callable[[float], datetime],
        queue_name: str,
        queue_file: Path,
        absence: Callable[[], Awaitable[str]],
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
        task: Callable[[], str],
        chrome_env: Mapping[str, str],
    ):
        approval = SendApproval()
        runner = OsaRunner(config.osa_timeout_s)
        launcher = AppLauncher(runner, config.poll_s, config.osa_timeout_s)
        keeper = FocusKeeper(runner)
        sets: list[Any] = []
        self._iwork = None
        mail = player = typer = safari = terminal = None
        bundles: dict[str, str] = {}
        if config.mail or config.screen:
            import AppKit
            import ApplicationServices
            import Quartz

            from jarvis.mac.clipboard import Clipboard
            from jarvis.mac.text_typer import TextTyper

            typer = TextTyper(
                ApplicationServices,
                AppKit,
                Quartz,
                Clipboard(AppKit.NSPasteboard.generalPasteboard()),
            )

        async def addresses() -> set[str]:
            return set() if mail is None else await mail.addresses()

        if config.calendar:
            bundles |= {"Calendar": "com.apple.iCal", "Reminders": "com.apple.reminders"}
            from jarvis.mac.calendar_book import CalendarBook
            from jarvis.mac.calendar_tools import CalendarTools
            from jarvis.mac.event_store import EventStore
            from jarvis.mac.reminder_book import ReminderBook
            from jarvis.mac.reminder_flags import ReminderFlags
            from jarvis.mac.reminders_tools import RemindersTools

            store = EventStore(config.eventkit_timeout_s)
            sets.append(
                RemindersTools(
                    ReminderBook(store, parse),
                    ReminderFlags(runner, launcher, keeper),
                    owner_label,
                    parse,
                    local,
                )
            )
            sets.append(
                CalendarTools(
                    CalendarBook(store, parse),
                    owner_label,
                    parse,
                    local,
                    addresses,
                )
            )
        if config.mail:
            bundles["Mail"] = "com.apple.mail"
            from jarvis.mac.mail_app import MailApp
            from jarvis.mac.mail_editor import MailEditor
            from jarvis.mac.mail_lister import MailLister
            from jarvis.mac.mail_reader import MailReader
            from jarvis.mac.mail_sender import MailSender
            from jarvis.mac.mail_settings import MailSettings
            from jarvis.mac.mail_settings_tools import MailSettingsTools
            from jarvis.mac.mail_tools import MailTools

            app = MailApp(runner, launcher, config.mail_timeout_s, config.poll_s)
            mail = MailReader(
                app,
                keeper,
                config.mail_guard,
                config.mail_search_days,
                config.mail_search_box_s,
            )
            sets.append(
                MailTools(
                    mail,
                    MailLister(app, keeper),
                    MailEditor(app, keeper),
                    MailSender(app, keeper, config.mail_timeout_s),
                    typer,
                    approval,
                    local,
                    readable,
                    writable,
                )
            )
            sets.append(MailSettingsTools(MailSettings(app, keeper)))
        if config.music or config.spotify:
            from jarvis.mac.player_remote import PlayerRemote

            player = PlayerRemote(runner, launcher, keeper, config.poll_s, config.osa_timeout_s)
        if config.music:
            bundles["Music"] = "com.apple.Music"
            from jarvis.mac.music_library import MusicLibrary
            from jarvis.mac.music_tools import MusicTools

            sets.append(
                MusicTools(
                    player,
                    MusicLibrary(
                        runner,
                        launcher,
                        keeper,
                        config.library_timeout_s,
                        queue_name,
                        queue_file,
                    ),
                )
            )
        if config.spotify:
            from jarvis.mac.spotify_remote import SpotifyRemote
            from jarvis.mac.spotify_tools import SpotifyTools

            sets.append(SpotifyTools(player, SpotifyRemote(runner, launcher, keeper)))
        if config.whatsapp:
            bundles["WhatsApp"] = "net.whatsapp.WhatsApp"
            import AppKit
            import ApplicationServices
            import Quartz

            from jarvis.mac.clipboard import Clipboard
            from jarvis.mac.whatsapp_app import WhatsAppApp
            from jarvis.mac.whatsapp_tools import WhatsAppTools

            sets.append(
                WhatsAppTools(
                    WhatsAppApp(
                        ApplicationServices,
                        AppKit,
                        Quartz,
                        Clipboard(AppKit.NSPasteboard.generalPasteboard()),
                        config.poll_s,
                        config.osa_timeout_s,
                    ),
                    keeper,
                    approval,
                    readable,
                )
            )
        if config.safari:
            from jarvis.mac.safari_app import SafariApp
            from jarvis.mac.safari_bookmarks import BOOKMARKS, SafariBookmarks
            from jarvis.mac.safari_page import SafariPage
            from jarvis.mac.safari_tools import SafariTools

            safari = SafariApp(runner, launcher, keeper)
            sets.append(
                SafariTools(
                    safari,
                    SafariPage(safari),
                    SafariBookmarks(BOOKMARKS),
                    approval,
                    readable,
                    writable,
                )
            )
        if config.terminal:
            from jarvis.mac.terminal_app import TerminalApp
            from jarvis.mac.terminal_tools import TerminalTools

            terminal = TerminalApp(runner)
            sets.append(TerminalTools(terminal, config.terminal_read_chars))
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
                    BookFile(Foundation, config.poll_s, config.books_download_s),
                    Quartz,
                    readable,
                    config.books_guard,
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
                IWorkApp(runner, launcher, name, config.iwork_timeout_s)
                for name in ("Pages", "Keynote", "Numbers")
            )
            self._iwork = IWorkTools(
                IWorkDocuments(
                    {".pages": pages, ".key": keynote, ".numbers": numbers},
                    keeper,
                    Foundation,
                    config.poll_s,
                    config.iwork_timeout_s,
                ),
                PagesDocument(pages),
                KeynoteDocument(keynote),
                NumbersDocument(numbers),
                IWorkContent(),
                owner_label,
                readable,
                writable,
                config.iwork_guard,
                task,
            )
            sets.append(self._iwork)
        self.chrome = None
        if config.chrome:
            import claude_agent_sdk

            from jarvis.mac.chrome_bridge import ChromeBridge
            from jarvis.mac.chrome_opener import BRIDGE_DIR, ChromeOpener

            cli = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"

            self.chrome = ChromeOpener(
                runner,
                launcher,
                keeper,
                config.chrome_bundle,
                config.poll_s,
                config.chrome_ready_s,
                sockets=BRIDGE_DIR,
                bridge=ChromeBridge(cli, chrome_env, config.poll_s),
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
                    absence,
                    owner_label,
                )
            )
        if bundles or safari is not None or terminal is not None:
            from jarvis.mac.app_front import AppFront
            from jarvis.mac.app_front_tools import AppFrontTools

            bundles["Notes"] = "com.apple.Notes"
            sets.append(AppFrontTools(AppFront(runner, launcher, bundles, safari, terminal)))
        self.typer = typer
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

    async def end(self, task_id: str):
        """Stops what the task left running in the apps: its Keynote slideshow."""
        if self._iwork is not None:
            await self._iwork.end(task_id)
