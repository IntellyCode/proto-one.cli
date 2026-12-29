"""The stand-ins of one test, shared by every run of the app in it."""

from tests.rig import seams
from tests.rig.clock import SetClock
from tests.rig.fake_claude import FakeClaude
from tests.rig.fake_mac import FakeMac
from tests.rig.run import Run
from tests.rig.setup import tuned
from tests.rig.voices import Voices


class Rig:
    """Claude, the Mac and the voices, in place of the real ones; `run` starts the app.

    `config` is the scenario config; `set(section={key: value})` changes it for the runs that
    follow. `machine` replaces the computer of the runs that follow. `faults["speech"]` makes the
    speech engine fail to load, `faults["user_write"]` is awaited ahead of each user turn's database
    write. `events` holds every published event.
    """

    def __init__(self, config, monkeypatch):
        self.config = config
        self.claude = FakeClaude()
        self.mac = FakeMac()
        self.voices = Voices()
        self.faults: dict[str, Exception] = {}
        self.gates: list = []
        self.events: list = []
        self.reflexed: list[str] = []
        self.clock = SetClock()
        self.machine = None
        seams.replace(
            monkeypatch,
            self.claude,
            self.voices,
            self.mac,
            self.faults,
            self.gates,
            self.events,
            self.reflexed,
            self.clock,
        )

    def set(self, **sections: dict):
        """Replaces keys of config sections."""
        self.config = tuned(self.config, **sections)

    def run(self, mode: str = "voice") -> Run:
        """One run of the app in `mode`."""
        return Run(self, self.config, mode)
