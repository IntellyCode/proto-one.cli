from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

BUNDLE = "com.apple.reminders"
FLAG = (
    'function run(a){const app=Application("com.apple.reminders");'
    'const l=app.lists.byName(a[1]);if(!l.exists())throw new Error("NO_REMINDER");'
    'const rs=l.reminders.whose({name:a[2]});const ids=rs.id();'
    'const i=ids.indexOf("x-apple-reminder://"+a[0]);if(i<0)throw new Error("NO_REMINDER");'
    'const r=rs[i];r.flagged=(a[3]==="true");return String(r.flagged())}'
)


class ReminderFlags:
    """The `flagged` property of a reminder through the Reminders scripting dictionary.

    `set(reminder_id, list_name, title, flagged)` finds the reminder among the reminders of
    `list_name` named `title` and matches its scripting id, `x-apple-reminder://` plus the
    EventKit identifier, exactly. It gives the flag to the reminder and returns whether
    Reminders now shows it. A closed Reminders starts hidden (`AppLauncher.ensure`), and the
    front goes back to the app that held it (`FocusKeeper`).
    """

    def __init__(self, runner: OsaRunner, launcher: AppLauncher, keeper: FocusKeeper):
        self._runner = runner
        self._launcher = launcher
        self._keeper = keeper

    async def set(
        self, reminder_id: str, list_name: str, title: str, flagged: bool
    ) -> bool:
        """Sets the reminder's flag and returns whether Reminders shows it."""
        before = await self._keeper.front()
        try:
            if not await self._launcher.ensure(BUNDLE):
                raise AccessError(
                    "Reminders is still starting; the request can run again in a moment."
                )
            reply = await self._ask(
                reminder_id, list_name, title, "true" if flagged else "false"
            )
        finally:
            await self._keeper.restore(before, BUNDLE)
        return reply == "true"

    async def _ask(self, reminder_id: str, list_name: str, title: str, value: str) -> str:
        try:
            return await self._runner.jxa(FLAG, reminder_id, list_name, title, value)
        except OsaError as error:
            if "NO_REMINDER" in str(error):
                raise ValueError(
                    f"No reminder named {title} with the identifier {reminder_id} is in "
                    f"the list {list_name}."
                ) from error
            if "-1743" in str(error):
                raise AccessError(
                    "Automation of Reminders for Terminal is off; the owner turns it on in "
                    "System Settings, Privacy & Security, Automation."
                ) from error
            raise
