import json

from jarvis.mac.scripted_app import ScriptedApp

FLAG = (
    'function run(a){const app=Application("com.apple.reminders");'
    'const missing="JARVIS:No reminder named "+a[2]+" with the identifier "+a[0]+'
    '" is in the list "+a[1]+".";'
    "const l=app.lists.byName(a[1]);if(!l.exists())throw new Error(missing);"
    "const rs=l.reminders.whose({name:a[2]});const ids=rs.id();"
    'const i=ids.indexOf("x-apple-reminder://"+a[0]);if(i<0)throw new Error(missing);'
    'const r=rs[i];r.flagged=(a[3]==="true");return String(r.flagged())}'
)
FLAGGED = (
    'function run(a){const app=Application("com.apple.reminders");'
    "return JSON.stringify(app.reminders.whose({flagged:true}).id())}"
)
PREFIX = "x-apple-reminder://"


class ReminderFlags:
    """The `flagged` property of a reminder through the Reminders scripting dictionary.

    A reminder's scripting id is `x-apple-reminder://` plus its EventKit identifier.
    """

    def __init__(self, app: ScriptedApp):
        self._app = app

    async def flagged(self) -> set[str]:
        """Returns the EventKit identifiers of the flagged reminders."""
        reply = await self._app.ask(FLAGGED, jxa=True)
        return {identifier.removeprefix(PREFIX) for identifier in json.loads(reply)}

    async def set(self, reminder_id: str, list_name: str, title: str, flagged: bool) -> bool:
        """Sets the flag of the reminder `title` in `list_name` and returns whether it shows.

        Raises:
            ValueError: That list holds no reminder of that title and identifier.
        """
        value = "true" if flagged else "false"
        reply = await self._app.ask(FLAG, reminder_id, list_name, title, value, jxa=True)
        return reply == "true"
