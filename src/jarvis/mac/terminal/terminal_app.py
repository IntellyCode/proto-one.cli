from jarvis.mac.scripted_app import ScriptedApp

OPEN = """on run argv
	tell application "Terminal"
		set shellLine to "cd " & quoted form of (item 1 of argv)
		if (item 2 of argv) is not "" then set shellLine to shellLine & " && " & (item 2 of argv)
		set newTab to do script shellLine
		repeat with w in windows
			if selected tab of w is newTab then return (id of w) as text
		end repeat
		return (id of front window) as text
	end tell
end run"""
ENTER = """on run argv
	tell application "Terminal"
		do script (item 2 of argv) in (window id ((item 1 of argv) as integer))
		return "ok"
	end tell
end run"""
RAISE = """on run argv
	tell application "Terminal"
		set index of window id ((item 1 of argv) as integer) to 1
		activate
		return "ok"
	end tell
end run"""
TEXT = """on run argv
	tell application "Terminal"
		return history of selected tab of window id ((item 1 of argv) as integer)
	end tell
end run"""
WINDOWS = """tell application "Terminal"
	set out to {}
	repeat with w in windows
		set end of out to ((id of w) as text) & tab & (name of w) & tab & ¬
			((busy of selected tab of w) as text)
	end repeat
	set AppleScript's text item delimiters to linefeed
	return out as text
end tell"""


class TerminalApp:
    """Opens Terminal tabs and runs text in them through AppleScript `do script`.

    Terminal stays behind the app in front; `raise_last` alone brings it forward. On a Mac set to
    prefer tabs, a new tab joins the front Terminal window.
    """

    def __init__(self, app: ScriptedApp):
        self._app = app
        self._window: int | None = None

    async def open(self, folder: str, command: str) -> int:
        """Opens a tab in `folder`, runs `command` there and returns its window's id."""
        self._window = int(await self._app.ask(OPEN, folder, command))
        return self._window

    async def enter(self, window: int, text: str):
        """Runs `text` as a line in the selected tab of the window with id `window`."""
        await self._app.ask(ENTER, str(window), text)
        self._window = window

    async def text(self, window: int) -> str:
        """Returns the scrollback text of the selected tab of the window with id `window`."""
        return await self._app.ask(TEXT, str(window))

    async def windows(self) -> list[str]:
        """Returns one `id<TAB>title<TAB>busy` line per Terminal window."""
        return (await self._app.ask(WINDOWS)).splitlines()

    async def raise_last(self):
        """Raises the window Jarvis last worked in and activates Terminal."""
        if self._window is None:
            raise ValueError("Jarvis has run nothing in Terminal yet; terminal_run opens a window.")
        await self._app.run(RAISE, str(self._window))
