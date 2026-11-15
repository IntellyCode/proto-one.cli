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
    body a tool returns. `music` serves the Apple Music tools and `spotify` the Spotify tools.
    `screen` serves the screen tools to every task that carries `screen`, a look at his screen,
    typing at his caret and the clipboard, and `copy_text` to System 1. `screen_presence_s` is
    how long after the owner's latest user turn the screen tools stay open.
    Every osascript call ends within `osa_timeout_s` seconds, every Music library call within
    `library_timeout_s` seconds, and reads app state every `poll_s` seconds. `approval_s`
    is how long a staged send or delete waits for the owner's yes.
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
    music: bool
    spotify: bool
    screen: bool
    screen_presence_s: PositiveFloat
    osa_timeout_s: PositiveFloat
    library_timeout_s: PositiveFloat
    poll_s: PositiveFloat
    approval_s: PositiveFloat
