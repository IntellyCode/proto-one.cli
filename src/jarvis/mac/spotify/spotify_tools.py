"""The Spotify tools: what plays, playback, settings and playing a URI."""

from typing import Literal

from pydantic import Field

from jarvis.mac.now_playing import detail_line, playing_line
from jarvis.mac.player_remote import PlayerRemote
from jarvis.mac.spotify.spotify_remote import SpotifyRemote
from jarvis.tools import Act, Args, Tool
from jarvis.tools.reply import EMPTY_SCHEMA


class Control(Args):
    """One playback action."""

    action: Literal["play", "pause", "playpause", "next", "previous"] = Field(
        description="What to do in Spotify."
    )


class Settings(Args):
    """The settings to write."""

    volume: int = Field(None, ge=0, le=100, description="The volume, 0 to 100.")
    shuffle: bool = Field(None, description="Shuffle on when true, off when false.")
    repeat: bool = Field(None, description="Repeat on when true, off when false.")
    position_s: float = Field(
        None, ge=0, description="How far into the current track to move, in seconds."
    )


class Play(Args):
    """What to play."""

    uri: str = Field(
        description="The Spotify URI, for example spotify:track:4uLU6hMCjMI75M1A2tKUQC."
    )
    context: str = Field(
        "",
        description="The album, playlist or artist URI to play the track inside, for example "
        "spotify:album:1DFixLWuPkv3KT3TnV35m3.",
    )


class SpotifyTools:
    """The Spotify tools; each answers with the player's state after it."""

    def __init__(self, player: PlayerRemote, remote: SpotifyRemote):
        self._player = player
        self._remote = remote

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the Spotify tools."""
        return [
            Tool(
                "spotify_now_playing",
                "Says what plays in Spotify.\n"
                "\n"
                "- The answer holds the track, its artist and album, the position and the length, "
                "then the track's URI and details: album artist, track and disc number, play "
                "count, starred, whether repeating and shuffling are available, and the artwork "
                "address.\n"
                "- `spotify_play` replays the URI.\n"
                "- It answers 'Nothing plays in Spotify.' while Spotify is stopped.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._now_playing,
                reads=True,
            ),
            Tool(
                "spotify_control",
                "Plays, pauses, toggles between them with `playpause`, skips to the next track or "
                "returns to the previous one in Spotify.\n"
                "\n"
                "- It answers with the state after the action.",
                Control,
                Act.CHANGE,
                self._control,
            ),
            Tool(
                "spotify_set",
                "Sets Spotify's volume, shuffle switch, repeat switch and playback position.\n"
                "\n"
                "- A value left out keeps its own.\n"
                "- It answers with the state after the change.",
                Settings,
                Act.CHANGE,
                self._set,
            ),
            Tool(
                "spotify_play",
                "Plays a Spotify track, album, playlist or artist by its URI.\n"
                "\n"
                "- A URI looks like spotify:track:4uLU6hMCjMI75M1A2tKUQC.\n"
                "- A link https://open.spotify.com/track/<id> gives spotify:track:<id>.",
                Play,
                Act.CHANGE,
                self._play,
            ),
        ]

    async def _now_playing(self, args: dict) -> str:
        record = await self._player.now()
        return "\n".join(filter(None, (playing_line(record), detail_line(record))))

    async def _control(self, args: Control) -> str:
        return playing_line(await self._player.act(args.action))

    async def _set(self, args: Settings) -> str:
        return playing_line(await self._player.set(**args.model_dump()))

    async def _play(self, args: Play) -> str:
        await self._remote.play(args.uri, args.context)
        return playing_line(await self._player.now())
