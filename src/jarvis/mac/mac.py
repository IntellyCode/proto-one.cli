from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mac_tools import MacTools
from jarvis.mac.osa_runner import OsaRunner


class Mac:
    """Jarvis's hands on the Mac: the app classes, the Chrome opener and the tools.

    `tools` is the `MacTools`; `chrome` is the `ChromeOpener` when `chrome` is on, else None;
    `typer` is the `TextTyper` when `mail` or `screen` is on, else None.
    The app classes of the areas switched off stay unbuilt, which keeps EventKit unloaded.
    `stage` stages a send or a delete for the owner's yes and returns the action's id.
    `queue_name` and `queue_file` name the playlist that plays albums and the file that holds
    its persistent id. With `screen`, the screen tools join the sets; a task's look, typing and
    copy run while `absence` returns an empty string, and System 1's copy runs on System 1's own
    owner check. Mail alerts of the calendar go to the addresses of Mail's accounts, read through
    the Mail reader while `mail` is on. `readable` returns None for a readable path and the
    policy's reason for any other; `mail_send`, `mail_compose` and `whatsapp_send_file` ask it
    for each attachment, and the Books tools for every database and book file they open.
    `writable` returns None for a path inside the task's write folders and the policy's reason
    for any other; the iWork tools
    ask it for every document they create, change, save, export to or move to the Trash,
    `mail_read` for the folder it saves attachments into, and
    `task` names the task of the running tool call. `end(task_id)` stops the slideshow a task
    left running.
    """

    def __init__(
        self,
        config: AutomationConfig,
        owner_label: str,
        parse: Callable[[str], float],
        local: Callable[[float], datetime],
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        queue_name: str,
        queue_file: Path,
        absence: Callable[[], Awaitable[str]],
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
        task: Callable[[], str],
    ):
        runner = OsaRunner(config.osa_timeout_s)
        launcher = AppLauncher(runner, config.poll_s, config.osa_timeout_s)
        keeper = FocusKeeper(runner)
        sets: list[Any] = []
        self._iwork = None
        mail = player = typer = None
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
                    stage,
                    owner_label,
                    parse,
                    local,
                )
            )
            sets.append(
                CalendarTools(
                    CalendarBook(store, parse),
                    stage,
                    owner_label,
                    parse,
                    local,
                    addresses,
                )
            )
        if config.mail:
            from jarvis.mac.mail_app import MailApp
            from jarvis.mac.mail_editor import MailEditor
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
                    MailEditor(app, keeper),
                    MailSender(app, keeper, config.mail_timeout_s),
                    typer,
                    stage,
                    owner_label,
                    local,
                    readable,
                    writable,
                    task,
                )
            )
            sets.append(MailSettingsTools(MailSettings(app, keeper), stage, owner_label))
        if config.music or config.spotify:
            from jarvis.mac.player_remote import PlayerRemote

            player = PlayerRemote(
                runner, launcher, keeper, config.poll_s, config.osa_timeout_s
            )
        if config.music:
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
                    stage,
                    owner_label,
                )
            )
        if config.spotify:
            from jarvis.mac.spotify_remote import SpotifyRemote
            from jarvis.mac.spotify_tools import SpotifyTools

            sets.append(SpotifyTools(player, SpotifyRemote(runner, launcher, keeper)))
        if config.whatsapp:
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
                    stage,
                    owner_label,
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
                    stage,
                    owner_label,
                    readable,
                    writable,
                )
            )
        if config.books:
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
                    stage,
                    owner_label,
                    readable,
                    writable,
                    config.iwork_guard,
                    task,
                )
            sets.append(self._iwork)
        self.chrome = None
        if config.chrome:
            from jarvis.mac.chrome_opener import BRIDGE_DIR, ChromeOpener

            self.chrome = ChromeOpener(
                runner,
                launcher,
                keeper,
                config.chrome_bundle,
                config.poll_s,
                config.chrome_ready_s,
                bridge=BRIDGE_DIR,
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
        self.typer = typer
        self.tools = MacTools(config, owner_label, sets)

    async def end(self, task_id: str):
        """Stops what the task left running in the apps: its Keynote slideshow."""
        if self._iwork is not None:
            await self._iwork.end(task_id)
