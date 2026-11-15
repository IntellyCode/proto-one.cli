from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

BUNDLE = "com.spotify.client"
PLAY_TRACK = """on run argv
  tell application id "com.spotify.client"
    play track (item 1 of argv)
  end tell
end run"""
PLAY_IN_CONTEXT = """on run argv
  tell application id "com.spotify.client"
    play track (item 1 of argv) in context (item 2 of argv)
  end tell
end run"""
URI_HINT = (
    "A Spotify URI starts with spotify:, for example "
    "spotify:track:4uLU6hMCjMI75M1A2tKUQC; an open.spotify.com/track/<id> link becomes "
    "spotify:track:<id>."
)


class SpotifyRemote:
    """Plays a Spotify track, album, playlist or artist by URI.

    `play(uri, context)` starts a closed Spotify hidden, raises `AccessError` when it misses
    its start deadline, runs `play track <uri> in context <context>`, and gives the front back
    to the app that held it. A value missing its `spotify:` prefix answers `ValueError` with
    the form to use. Both scripts are module constants run through `OsaRunner`.
    """

    def __init__(self, runner: OsaRunner, launcher: AppLauncher, keeper: FocusKeeper):
        self._runner = runner
        self._launcher = launcher
        self._keeper = keeper

    async def play(self, uri: str, context: str = ""):
        """Plays `uri`, inside `context` when it is given."""
        target = _uri(uri)
        where = _uri(context) if context else ""
        before = await self._keeper.front()
        try:
            if not await self._launcher.ensure(BUNDLE):
                raise AccessError(
                    "Spotify is still starting; the request can run again in a moment."
                )
            if where:
                await self._ask(PLAY_IN_CONTEXT, target, where)
            else:
                await self._ask(PLAY_TRACK, target)
        finally:
            await self._keeper.restore(before, BUNDLE)

    async def _ask(self, script: str, *args: str) -> str:
        try:
            return await self._runner.applescript(script, *args)
        except OsaError as error:
            if "-1743" in str(error):
                raise AccessError(
                    "Automation of Spotify for Terminal is off; the owner turns it on in "
                    "System Settings, Privacy & Security, Automation."
                ) from error
            raise


def _uri(value: str) -> str:
    if not value.startswith("spotify:"):
        raise ValueError(URI_HINT)
    return value
