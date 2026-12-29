from pydantic import BaseModel


class AutomationConfig(BaseModel):
    """The switch of each app Jarvis acts in; a switched-on app serves its tools to System 1.

    `chrome` serves the Chrome tools, `calendar` Calendar and Reminders, `mail` Mail, `music`
    Apple Music, `spotify` Spotify, `safari` Safari, `whatsapp` WhatsApp, `books` Apple Books,
    `iwork` Pages, Keynote and Numbers, `screen` the look at the owner's screen, typing at his
    caret and the clipboard, and `terminal` the Terminal windows. Mail, WhatsApp and Safari
    stage each send for the owner's yes, and `iwork` changes documents inside the write folders.
    """

    chrome: bool
    calendar: bool
    mail: bool
    music: bool
    spotify: bool
    safari: bool
    whatsapp: bool
    books: bool
    iwork: bool
    screen: bool
    terminal: bool
