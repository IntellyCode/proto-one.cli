"""The one stand-in at the scripting boundary: a real runner over the scripted Mac."""

from jarvis.mac.app_launcher import RUNNING, AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail.mail_app import MailApp
from jarvis.mac.osa_runner import OsaRunner
from jarvis.mac.scripted_app import ScriptedApp
from tests.rig.fake_mac import FakeMac

FRONT_APP = "501\tcom.apple.Terminal"


class ScriptedMac(FakeMac):
    """`FakeMac` that lists each script run and its time limit.

    The launch and front checks stay out of both.
    """

    def __init__(self):
        super().__init__()
        self.limits: list[float | None] = []

    def queue(self, bundle: str, *outputs: str | BaseException):
        """Answers each following script with the next of `outputs`, then with an empty string.

        The app asked takes the front with each script, so a restore shows in `ran(RAISE)`.
        """
        waiting = list(outputs)
        front = [FRONT_APP]

        async def answer(*args: str) -> str:
            front[0] = f"777\t{bundle}"
            value = waiting.pop(0) if waiting else ""
            if isinstance(value, BaseException):
                raise value
            return value

        async def read_front(*args: str) -> str:
            return front[0]

        async def give_back(*args: str) -> str:
            front[0] = FRONT_APP
            return "ok"

        self.rule("", answer)
        self.rule(RUNNING, "true")
        self.rule("frontmost:true", read_front)
        self.rule("unixId:parseInt", give_back)

    @property
    def scripts(self) -> list[tuple[str, tuple[str, ...]]]:
        """Each script an adapter ran, with its argv."""
        found = []
        for command in self.calls:
            if command[0] != "osascript" or RUNNING in " ".join(command):
                continue
            end = command.index("--") if "--" in command else len(command)
            script = command[command.index("-e") + 1]
            if "frontmost:true" not in script and "unixId:parseInt" not in script:
                found.append((script, command[end + 1 :]))
        return found


class ScriptedRunner(OsaRunner):
    """`OsaRunner` whose commands land in a `ScriptedMac`."""

    def __init__(self, mac: ScriptedMac):
        super().__init__()
        self._mac = mac

    async def run(self, *command: str, timeout_s: float | None = None) -> str:
        """Hands the command to the scripted Mac and records a script's time limit."""
        text = " ".join(command)
        if not any(mark in text for mark in (RUNNING, "frontmost:true", "unixId:parseInt")):
            self._mac.limits.append(timeout_s)
        return await self._mac.run(*command)


def scripted(name: str, bundle: str) -> tuple[ScriptedApp, ScriptedMac]:
    """Returns the app `name` over a fresh scripted Mac on which it runs."""
    mac = ScriptedMac()
    runner = ScriptedRunner(mac)
    app = ScriptedApp(name, bundle, runner, AppLauncher(runner), FocusKeeper(runner))
    return app, mac


def mail_app(*outputs: str | BaseException, **limits) -> tuple[MailApp, ScriptedMac]:
    """Returns Mail over a scripted Mac that answers its scripts with `outputs` in turn.

    `limits` are `MailApp`'s own keyword arguments.
    """
    app, mac = scripted("Mail", "com.apple.mail")
    mac.queue("com.apple.mail", *outputs)
    return MailApp(app, **{"poll_s": 0.0, **limits}), mac
