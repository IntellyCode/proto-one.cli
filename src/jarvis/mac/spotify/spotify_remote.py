from jarvis.mac.scripted_app import ScriptedApp

STATE = """on run argv
  tell application id "com.spotify.client"
    set s to player state as text
    if s is "stopped" then return s
    set starredFlag to ""
    set albumArtist to ""
    set trackNo to ""
    set discNo to ""
    set playedCount to ""
    set artworkUrl to ""
    set repeatFlag to ""
    set shuffleFlag to ""
    try
      set starredFlag to (starred of current track) as text
    end try
    try
      set albumArtist to (album artist of current track) as text
    end try
    try
      set trackNo to (track number of current track) as text
    end try
    try
      set discNo to (disc number of current track) as text
    end try
    try
      set playedCount to (played count of current track) as text
    end try
    try
      set artworkUrl to (artwork url of current track) as text
    end try
    try
      set repeatFlag to (repeating enabled) as text
    end try
    try
      set shuffleFlag to (shuffling enabled) as text
    end try
    return s & tab & (name of current track) & tab & (artist of current track) & tab & ¬
      (album of current track) & tab & (player position as text) & tab & ¬
      ((duration of current track) as text) & tab & (spotify url of current track) & tab & ¬
      starredFlag & tab & albumArtist & tab & trackNo & tab & discNo & tab & playedCount & ¬
      tab & artworkUrl & tab & repeatFlag & tab & shuffleFlag
  end tell
end run"""
SETTINGS = """function run(a){const app=Application("com.spotify.client");
const s=JSON.parse(a[0]);
if(s.volume!==null)app.soundVolume=s.volume;
if(s.shuffle!==null)app.shuffling=s.shuffle;
if(s.repeat!==null)app.repeating=s.repeat;
if(s.position!==null)app.playerPosition=s.position;
return "ok"}"""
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
    """Plays a Spotify track, album, playlist or artist by URI."""

    def __init__(self, app: ScriptedApp):
        self._app = app

    async def play(self, uri: str, context: str = ""):
        """Plays `uri`, inside `context` when it is given.

        Raises:
            ValueError: `uri` or `context` lacks its `spotify:` prefix.
        """
        target = _uri(uri)
        if context:
            await self._app.ask(PLAY_IN_CONTEXT, target, _uri(context))
        else:
            await self._app.ask(PLAY_TRACK, target)


def _uri(value: str) -> str:
    if not value.startswith("spotify:"):
        raise ValueError(URI_HINT)
    return value
