"""The Spotify tools of a worker: playback, settings and playing a URI."""

from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.now_playing import detail_line, playing_line
from jarvis.mac.player_remote import PlayerRemote
from jarvis.mac.spotify_remote import SpotifyRemote
from jarvis.mac.tool_reply import guarded
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text

NOW_PLAYING = (
    "spotify_now_playing",
    "Says what plays in Spotify.\n"
    "\n"
    "- The answer holds the track, its artist and album, the position and the length, then "
    "the track's URI and details: album artist, track and disc number, play count, starred, "
    "whether repeating and shuffling are available, and the artwork address.\n"
    "- `spotify_play` replays the URI.\n"
    "- It answers 'Nothing plays in Spotify.' while Spotify is stopped.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

CONTROL = (
    "spotify_control",
    "Plays, pauses, toggles between them with `playpause`, skips to the next track or returns "
    "to the previous one in Spotify.\n"
    "\n"
    "- It answers with the state after the action.",
    {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["play", "pause", "playpause", "next", "previous"],
                "description": "What to do in Spotify.",
            }
        },
        "required": ["action"],
    },
)

SET = (
    "spotify_set",
    "Sets Spotify's volume, shuffle switch, repeat switch and playback position.\n"
    "\n"
    "- A value left out keeps its own.\n"
    "- It answers with the state after the change.",
    {
        "type": "object",
        "properties": {
            "volume": {
                "type": "integer",
                "minimum": 0,
                "maximum": 100,
                "description": "The volume, 0 to 100.",
            },
            "shuffle": {"type": "boolean", "description": "Shuffle on when true, off when false."},
            "repeat": {"type": "boolean", "description": "Repeat on when true, off when false."},
            "position_s": {
                "type": "number",
                "minimum": 0,
                "description": "How far into the current track to move, in seconds.",
            },
        },
    },
)

PLAY = (
    "spotify_play",
    "Plays a Spotify track, album, playlist or artist by its URI.\n"
    "\n"
    "- A URI looks like spotify:track:4uLU6hMCjMI75M1A2tKUQC.\n"
    "- A link https://open.spotify.com/track/<id> gives spotify:track:<id>.",
    {
        "type": "object",
        "properties": {
            "uri": {
                "type": "string",
                "description": "The Spotify URI, for example spotify:track:4uLU6hMCjMI75M1A2tKUQC.",
            },
            "context": {
                "type": "string",
                "description": "The album, playlist or artist URI to play the track inside, "
                "for example spotify:album:1DFixLWuPkv3KT3TnV35m3.",
            },
        },
        "required": ["uri"],
    },
)


class SpotifyTools:
    """The Spotify tools of a worker.

    `tools()` returns a fresh list of every Spotify tool; each answers with the player's
    state after the change.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = "Spotify: now playing, playback control, volume, and playing a track or playlist."
    JUDGED: frozenset[str] = frozenset()

    def __init__(self, player: PlayerRemote, remote: SpotifyRemote):
        self._player = player
        self._remote = remote

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the Spotify tools."""
        return [
            tool(*NOW_PLAYING)(guarded(self._now_playing)),
            tool(*CONTROL)(guarded(self._control)),
            tool(*SET)(guarded(self._set)),
            tool(*PLAY)(guarded(self._play)),
        ]

    async def _now_playing(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._player.now("spotify")
        return text("\n".join(filter(None, (playing_line(record), detail_line(record)))))

    async def _control(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(playing_line(await self._player.act("spotify", args["action"])))

    async def _set(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._player.set(
            "spotify",
            volume=args.get("volume"),
            shuffle=args.get("shuffle"),
            repeat=args.get("repeat"),
            position_s=args.get("position_s"),
        )
        return text(playing_line(record))

    async def _play(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._remote.play(args["uri"], args.get("context", ""))
        return text(playing_line(await self._player.now("spotify")))
