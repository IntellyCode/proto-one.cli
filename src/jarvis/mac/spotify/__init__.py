"""Spotify: what plays, its controls and settings, and playing a URI."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "Spotify"
BUNDLE = "com.spotify.client"


def _tools(context: MacContext) -> list[Tool]:
    from jarvis.mac.player_remote import PlayerRemote
    from jarvis.mac.spotify.spotify_remote import SETTINGS, STATE, SpotifyRemote
    from jarvis.mac.spotify.spotify_tools import SpotifyTools

    app = context.app(NAME, BUNDLE)
    return SpotifyTools(PlayerRemote(app, STATE, SETTINGS), SpotifyRemote(app)).tools()


SPOTIFY = App(
    switch="spotify",
    line="Spotify: now playing, playback control, volume, and playing a track or playlist.",
    look_line="Spotify: now playing.",
    tools=_tools,
    automation=(NAME,),
)
