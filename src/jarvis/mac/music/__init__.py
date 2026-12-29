"""Apple Music: now playing, playback, the library, playlists, ratings, AirPlay and EQ."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "Music"
BUNDLE = "com.apple.Music"


def _tools(context: MacContext) -> list[Tool]:
    from jarvis.mac.music.music_library import MusicLibrary
    from jarvis.mac.music.music_tools import MusicTools
    from jarvis.mac.music.player_scripts import MUSIC_ACT, MUSIC_ONLY, SETTINGS_MUSIC, STATE_MUSIC
    from jarvis.mac.player_remote import PlayerRemote

    app = context.app(NAME, BUNDLE)
    player = PlayerRemote(app, STATE_MUSIC, SETTINGS_MUSIC, MUSIC_ACT, MUSIC_ONLY)
    library = MusicLibrary(app, context.queue_name, context.queue_file)
    return MusicTools(player, library).tools()


MUSIC = App(
    switch="music",
    line="Apple Music: now playing, playback control, search, playlists and their tracks, "
    "ratings, AirPlay and the equaliser.",
    look_line="Apple Music: now playing, search, playlists and their tracks.",
    tools=_tools,
    automation=(NAME,),
    windows={NAME: BUNDLE},
)
