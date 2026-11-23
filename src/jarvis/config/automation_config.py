from typing import Literal

from pydantic import BaseModel, PositiveFloat, PositiveInt

from jarvis.contracts.literals import WorkerModel


class AutomationConfig(BaseModel):
    """Jarvis's hands on the Mac: Chrome, Calendar and Reminders, Mail and music.

    `chrome` gives the Chrome tools to every task the owner starts; Chrome opens in the
    background when it is closed and waits up to `chrome_ready_s` seconds for its extension,
    and `chrome_bundle` names the app. `calendar` serves the Calendar and Reminders tools
    through EventKit, each call ending within `eventkit_timeout_s` seconds. `mail` serves the
    Mail tools: System 1's reads start a background task on `mail_model`, each Mail call ends
    within `mail_timeout_s` seconds, and `mail_guard` is the most characters of one message
    body a tool returns, and `mail_search_days` is how many days back `mail_search` reaches
    unless a call names more; `mail_search_box_s` is the seconds one inbox may take for one
    search script. `music` serves the Apple Music tools and `spotify` the Spotify tools.
    `safari` serves the Safari tools to the workers: tabs, pages, bookmarks and staged page acts.
    `whatsapp` serves the WhatsApp tools to the workers: chats found, opened and scrolled, and
    messages, files and calls staged for the owner's yes.
    `books` serves the Apple Books tools to the workers: the library, a book's contents and text,
    and its highlights; `books_guard` is the most characters of book text one reply returns, and
    `books_download_s` how long a read waits for a book iCloud keeps online only.
    `iwork` serves the Pages, Keynote and Numbers tools to the workers: documents read under the
    read rules, created, edited, saved and exported inside the task's write folders, and moved to
    the Trash after the owner's yes; `iwork_guard` is the most characters one read returns, and
    one iWork call ends within `iwork_timeout_s` seconds.
    `screen` serves the screen tools to every task that carries `screen`, a look at his screen,
    typing at his caret and the clipboard, and `type_text` and `copy_text` to System 1.
    `screen_presence_s` is how long after the owner's latest user turn the screen tools stay open.
    Every osascript call ends within `osa_timeout_s` seconds, every Music library call within
    `library_timeout_s` seconds, and reads app state every `poll_s` seconds. `approval_s`
    is how long a staged send or delete waits for the owner's yes. `confirm` sets how that yes
    is heard: `general` takes a yes in the owner's voice at band `tentative` or `known` when
    the owner's own turn came before the read-back, and `strict` takes a yes at band `known`.
    """

    chrome: bool
    chrome_bundle: str
    chrome_ready_s: PositiveFloat
    calendar: bool
    eventkit_timeout_s: PositiveFloat
    mail: bool
    mail_model: WorkerModel
    mail_timeout_s: PositiveFloat
    mail_guard: PositiveInt
    mail_search_days: PositiveInt
    mail_search_box_s: PositiveFloat
    music: bool
    spotify: bool
    safari: bool
    whatsapp: bool
    books: bool
    books_guard: PositiveInt
    books_download_s: PositiveFloat
    iwork: bool
    iwork_guard: PositiveInt
    iwork_timeout_s: PositiveFloat
    screen: bool
    screen_presence_s: PositiveFloat
    osa_timeout_s: PositiveFloat
    library_timeout_s: PositiveFloat
    poll_s: PositiveFloat
    approval_s: PositiveFloat
    confirm: Literal["general", "strict"]
