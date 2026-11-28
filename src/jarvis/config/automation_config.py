from pydantic import BaseModel, PositiveFloat, PositiveInt


class AutomationConfig(BaseModel):
    """Jarvis's hands on the Mac: Chrome, Calendar and Reminders, Mail, music and the apps.

    Every switched-on area serves its tools to System 1. `chrome` serves the Chrome tools;
    Chrome opens in the background when it is closed and waits up to `chrome_ready_s` seconds
    for its extension, and `chrome_bundle` names the app. `calendar` serves the Calendar and
    Reminders tools through EventKit, each call ending within `eventkit_timeout_s` seconds.
    `mail` serves the Mail tools: each Mail call ends within `mail_timeout_s` seconds,
    `mail_guard` is the most characters of one message body a tool returns, `mail_search_days`
    is how many days back `mail_search` reaches unless a call names more, and
    `mail_search_box_s` is the seconds one inbox may take for one search script. `music` serves
    the Apple Music tools and `spotify` the Spotify tools. `safari` serves the Safari tools:
    tabs, pages, bookmarks, clicks and fills, with a submit staged for the owner's yes.
    `whatsapp` serves the WhatsApp tools: chats found, opened and scrolled, files and calls, with
    a sent message staged for the owner's yes. `books` serves the Apple Books tools: the library,
    a book's contents and text, and its highlights; `books_guard` is the most characters of book
    text one reply returns, and `books_download_s` how long a read waits for a book iCloud keeps
    online only. `iwork` serves the Pages, Keynote and Numbers tools: documents read under the
    read rules and created, edited, saved, exported and moved to the Trash inside the write
    folders; `iwork_guard` is the most characters one read returns, and one iWork call ends
    within `iwork_timeout_s` seconds. `screen` serves the screen tools: a look at the owner's
    screen, typing at his caret and the clipboard. `terminal` serves the Terminal tools: a window
    opened in a folder, lines entered in a window, a window's text read (`terminal_read_chars` is
    the most characters of scrollback one read returns). Every osascript call ends within
    `osa_timeout_s` seconds, every Music library call within `library_timeout_s` seconds, and
    the tools read app state every `poll_s` seconds.
    """

    chrome: bool
    chrome_bundle: str
    chrome_ready_s: PositiveFloat
    calendar: bool
    eventkit_timeout_s: PositiveFloat
    mail: bool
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
    terminal: bool
    terminal_read_chars: PositiveInt
    osa_timeout_s: PositiveFloat
    library_timeout_s: PositiveFloat
    poll_s: PositiveFloat
