"""The apps that declare themselves, one folder each."""

from jarvis.mac.calendar import CALENDAR
from jarvis.mac.mail import MAIL
from jarvis.mac.reminders import REMINDERS
from jarvis.mac.safari import SAFARI
from jarvis.mac.spotify import SPOTIFY
from jarvis.mac.terminal import TERMINAL

APPS = (REMINDERS, CALENDAR, MAIL, SPOTIFY, SAFARI, TERMINAL)
