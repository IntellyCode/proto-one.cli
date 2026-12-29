"""The apps of the Mac, one folder each, in the order they are served."""

from jarvis.mac.books import BOOKS
from jarvis.mac.calendar import CALENDAR
from jarvis.mac.iwork import IWORK
from jarvis.mac.mail import MAIL
from jarvis.mac.music import MUSIC
from jarvis.mac.reminders import REMINDERS
from jarvis.mac.safari import SAFARI
from jarvis.mac.screen import SCREEN
from jarvis.mac.spotify import SPOTIFY
from jarvis.mac.terminal import TERMINAL
from jarvis.mac.whatsapp import WHATSAPP

APPS = (
    REMINDERS,
    CALENDAR,
    MAIL,
    MUSIC,
    SPOTIFY,
    WHATSAPP,
    SAFARI,
    TERMINAL,
    BOOKS,
    IWORK,
    SCREEN,
)
