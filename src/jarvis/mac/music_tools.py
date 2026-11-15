"""The Apple Music tools of a worker: playback, settings, library, playlists, ratings and EQ."""

from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.mac.music_library import MusicLibrary
from jarvis.mac.now_playing import clock, playing_line
from jarvis.mac.player_remote import PlayerRemote
from jarvis.mac.tool_reply import guarded, text

READ_ONLY = ToolAnnotations(readOnlyHint=True)
_STAGED = (
    "Staged as {id}. The gate reads this back to {owner} in its turn, one staged action at a "
    "time: «{readback}». Finish the parts of the task that stand without his answer, then end "
    "your turn and name the open action in `detail`. A message follows with `{id} done: ...`, "
    "`{id} failed: ...`, `{id} dropped: ...` or `{id} expired: ...`."
)

NOW_PLAYING = (
    "music_now_playing",
    "Says what plays in Music: the track, its artist and album, the position and the length. "
    "It answers 'Nothing plays in Music.' while Music is stopped.",
    {"type": "object", "properties": {}},
    READ_ONLY,
)

CONTROL = (
    "music_control",
    "Plays, pauses, stops, resumes, moves to the next track or back to the previous one, "
    "returns to the start of the track (back_track), or rewinds and fast-forwards in Music. It "
    "answers with the state after the action.",
    {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "play",
                    "pause",
                    "next",
                    "previous",
                    "stop",
                    "resume",
                    "rewind",
                    "fast_forward",
                    "back_track",
                ],
                "description": "What to do in Music.",
            }
        },
        "required": ["action"],
    },
)

SET = (
    "music_set",
    "Sets Music's volume, mute, shuffle switch, repeat mode and playback position. A value "
    "left out keeps its own. It answers with the state after the change.",
    {
        "type": "object",
        "properties": {
            "volume": {
                "type": "integer",
                "minimum": 0,
                "maximum": 100,
                "description": "The volume, 0 to 100.",
            },
            "mute": {"type": "boolean", "description": "True mutes Music; false unmutes it."},
            "shuffle": {"type": "boolean", "description": "Shuffle on when true, off when false."},
            "repeat": {
                "type": "string",
                "enum": ["off", "one", "all"],
                "description": "What Music repeats: off, the one track, or the whole list.",
            },
            "position_s": {
                "type": "number",
                "minimum": 0,
                "description": "How far into the current track to move, in seconds.",
            },
        },
    },
)

SEARCH = (
    "music_search",
    "Searches the Music library by name for songs, albums or artists. Each line carries the "
    "track's `id:<id>`, which music_play and music_playlist_add take. To queue songs, add "
    "them to a playlist with music_playlist_add and play the playlist.",
    {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The name to search for."},
            "kind": {
                "type": "string",
                "enum": ["songs", "albums", "artists", "all"],
                "description": "What to search: songs, albums, artists, or all of them.",
            },
            "n": {
                "type": "integer",
                "minimum": 1,
                "maximum": 200,
                "default": 20,
                "description": "How many results to list, up to 200.",
            },
        },
        "required": ["query"],
    },
    READ_ONLY,
)

PLAY = (
    "music_play",
    "Plays a track by the id music_search gave, a playlist by name, or a whole album from the "
    "library in track order, on shuffle when asked; give one of track_id, playlist and album. "
    "An album plays through the playlist 'Album queue'. It answers with the state after the "
    "change.",
    {
        "type": "object",
        "properties": {
            "track_id": {
                "type": "string",
                "description": "The track's id, as music_search wrote it after `id:`.",
            },
            "playlist": {"type": "string", "description": "The playlist's name."},
            "album": {
                "type": "string",
                "description": "An album's name in the library, for example 'Blue'.",
            },
            "artist": {
                "type": "string",
                "description": "The album's artist, for when two albums share a name.",
            },
            "shuffle": {
                "type": "boolean",
                "description": "Shuffle the playlist when true.",
            },
        },
    },
)

PLAYLISTS = (
    "music_playlists",
    "Lists the Music playlists with their names and the number of songs each holds.",
    {"type": "object", "properties": {}},
    READ_ONLY,
)

PLAYLIST_TRACKS = (
    "music_playlist_tracks",
    "Lists the tracks of a Music playlist with their ids, which music_play takes and "
    "music_playlist_remove removes.",
    {
        "type": "object",
        "properties": {
            "playlist": {"type": "string", "description": "The playlist's name."},
            "n": {
                "type": "integer",
                "minimum": 1,
                "maximum": 200,
                "default": 20,
                "description": "How many tracks to list, up to 200.",
            },
        },
        "required": ["playlist"],
    },
    READ_ONLY,
)

PLAYLIST_CREATE = (
    "music_playlist_create",
    "Creates a Music playlist with the name given. A playlist that already carries the name "
    "stays as it is.",
    {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "The new playlist's name."}},
        "required": ["name"],
    },
)

PLAYLIST_RENAME = (
    "music_playlist_rename",
    "Renames a Music playlist.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The playlist's name now."},
            "new_name": {"type": "string", "description": "The new name."},
        },
        "required": ["name", "new_name"],
    },
)

PLAYLIST_ADD = (
    "music_playlist_add",
    "Adds tracks to a Music playlist by the ids music_search gave. It answers with how many "
    "tracks it added.",
    {
        "type": "object",
        "properties": {
            "playlist": {"type": "string", "description": "The playlist's name."},
            "track_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "The tracks' ids, as music_search wrote them after `id:`.",
            },
        },
        "required": ["playlist", "track_ids"],
    },
)

PLAYLIST_REMOVE = (
    "music_playlist_remove",
    "Removes a track from a Music playlist, keeping the track in the library. It stages the "
    "removal and answers with a read-back; the gate reads it to the owner, and the removal runs "
    "after his yes.",
    {
        "type": "object",
        "properties": {
            "playlist": {"type": "string", "description": "The playlist's name."},
            "track_id": {
                "type": "string",
                "description": "The track's id, as music_playlist_tracks wrote it.",
            },
        },
        "required": ["playlist", "track_id"],
    },
)

PLAYLIST_DELETE = (
    "music_playlist_delete",
    "Deletes a Music playlist, keeping its songs in the library. It stages the delete and "
    "answers with a read-back; the gate reads it to the owner, and the delete runs after his "
    "yes.",
    {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "The playlist's name."}},
        "required": ["name"],
    },
)

RATE = (
    "music_rate",
    "Marks the current track, or the track with the id given, as favorited, disliked, or with "
    "a rating from 0 to 100, which is Music's own scale. A value left out keeps its own.",
    {
        "type": "object",
        "properties": {
            "track_id": {
                "type": "string",
                "description": "The track's id; the current track when left out.",
            },
            "favorited": {"type": "boolean", "description": "Favorite the track when true."},
            "disliked": {"type": "boolean", "description": "Dislike the track when true."},
            "rating": {
                "type": "integer",
                "minimum": 0,
                "maximum": 100,
                "description": "Music's rating, 0 to 100.",
            },
        },
    },
)

AIRPLAY = (
    "music_airplay",
    "Lists Music's AirPlay devices with the one that plays selected. With names, those devices "
    "become the selected ones.",
    {
        "type": "object",
        "properties": {
            "select": {
                "type": "array",
                "items": {"type": "string"},
                "description": "The AirPlay devices to play through.",
            }
        },
    },
)

EQ = (
    "music_eq",
    "Sets Music's equalizer preset and on-off switch, and answers with the equalizer state "
    "after.",
    {
        "type": "object",
        "properties": {
            "preset": {"type": "string", "description": "The equalizer preset's name."},
            "enabled": {"type": "boolean", "description": "The equalizer on when true."},
        },
    },
)


class MusicTools:
    """The Apple Music tools of a worker.

    `tools()` returns a fresh list of every Music tool. The staging tools
    (`music_playlist_remove`, `music_playlist_delete`) resolve the item, pass the action to
    `stage` with its read-back, and answer with the staging line.
    """

    def __init__(
        self,
        player: PlayerRemote,
        library: MusicLibrary,
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        owner_label: str,
    ):
        self._player = player
        self._library = library
        self._stage = stage
        self._owner_label = owner_label

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the Music tools."""
        return [
            tool(*NOW_PLAYING)(guarded(self._now_playing)),
            tool(*CONTROL)(guarded(self._control)),
            tool(*SET)(guarded(self._set)),
            tool(*SEARCH)(guarded(self._search)),
            tool(*PLAY)(guarded(self._play)),
            tool(*PLAYLISTS)(guarded(self._playlists)),
            tool(*PLAYLIST_TRACKS)(guarded(self._playlist_tracks)),
            tool(*PLAYLIST_CREATE)(guarded(self._playlist_create)),
            tool(*PLAYLIST_RENAME)(guarded(self._playlist_rename)),
            tool(*PLAYLIST_ADD)(guarded(self._playlist_add)),
            tool(*PLAYLIST_REMOVE)(guarded(self._playlist_remove)),
            tool(*PLAYLIST_DELETE)(guarded(self._playlist_delete)),
            tool(*RATE)(guarded(self._rate)),
            tool(*AIRPLAY)(guarded(self._airplay)),
            tool(*EQ)(guarded(self._eq)),
        ]

    async def _now_playing(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(playing_line(await self._player.now("music")))

    async def _control(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(playing_line(await self._player.act("music", args["action"])))

    async def _set(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._player.set(
            "music",
            volume=args.get("volume"),
            shuffle=args.get("shuffle"),
            repeat=args.get("repeat"),
            position_s=args.get("position_s"),
            mute=args.get("mute"),
        )
        return text(playing_line(record))

    async def _search(self, args: dict[str, Any]) -> dict[str, Any]:
        tracks = await self._library.search(
            args["query"], args.get("kind", "songs"), args.get("n", 20)
        )
        if not tracks:
            return text(f"Nothing in the Music library matches {args['query']}.")
        return text("\n".join(_track_line(track) for track in tracks))

    async def _play(self, args: dict[str, Any]) -> dict[str, Any]:
        given = [key for key in ("track_id", "playlist", "album") if args.get(key)]
        if len(given) != 1:
            raise ValueError("Give one of track_id, playlist and album.")
        if args.get("track_id"):
            await self._library.play_track(args["track_id"])
        elif args.get("playlist"):
            await self._library.play_playlist(args["playlist"], args.get("shuffle"))
        else:
            await self._library.play_album(
                args["album"], args.get("artist", ""), args.get("shuffle")
            )
        return text(playing_line(await self._player.now("music")))

    async def _playlists(self, args: dict[str, Any]) -> dict[str, Any]:
        playlists = await self._library.playlists()
        if not playlists:
            return text("The Music library holds no playlists.")
        return text("\n".join(_playlist_line(playlist) for playlist in playlists))

    async def _playlist_tracks(self, args: dict[str, Any]) -> dict[str, Any]:
        tracks = await self._library.tracks(args["playlist"], args.get("n", 20))
        if not tracks:
            return text(f"The playlist {args['playlist']} holds no tracks.")
        return text("\n".join(_track_line(track) for track in tracks))

    async def _playlist_create(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._library.create_playlist(args["name"])
        return text(f"Playlist {args['name']} is ready.")

    async def _playlist_rename(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._library.rename_playlist(args["name"], args["new_name"])
        return text(f"Renamed the playlist {args['name']} to {args['new_name']}.")

    async def _playlist_add(self, args: dict[str, Any]) -> dict[str, Any]:
        track_ids = args["track_ids"]
        await self._library.add_to_playlist(args["playlist"], track_ids)
        return text(f"Added {len(track_ids)} tracks to the playlist {args['playlist']}.")

    async def _playlist_remove(self, args: dict[str, Any]) -> dict[str, Any]:
        playlist, track_id = args["playlist"], args["track_id"]
        track = await self._track(playlist, track_id)
        readback = f"Remove «{track['name']}» by {track['artist']} from the playlist {playlist}."

        async def run() -> str:
            await self._library.remove_from_playlist(playlist, track_id)
            return f"Removed «{track['name']}» by {track['artist']} from the playlist {playlist}."

        return text(_staged(self._stage(readback, run), self._owner_label, readback))

    async def _playlist_delete(self, args: dict[str, Any]) -> dict[str, Any]:
        name = args["name"]
        playlists = await self._library.playlists()
        count = _count(playlists, name)
        readback = f"Delete the playlist {name} with {count} songs."

        async def run() -> str:
            await self._library.delete_playlist(name)
            return f"Deleted the playlist {name}."

        return text(_staged(self._stage(readback, run), self._owner_label, readback))

    async def _rate(self, args: dict[str, Any]) -> dict[str, Any]:
        track_id = args.get("track_id") or None
        await self._library.rate(
            track_id, args.get("favorited"), args.get("disliked"), args.get("rating")
        )
        return text(f"Marked {track_id or 'the current track'}.")

    async def _airplay(self, args: dict[str, Any]) -> dict[str, Any]:
        devices = await self._library.airplay(args.get("select"))
        if not devices:
            return text("Music lists no AirPlay devices.")
        return text("\n".join(_device_line(device) for device in devices))

    async def _eq(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._library.eq(args.get("preset"), args.get("enabled")))

    async def _track(self, playlist: str, track_id: str) -> dict:
        """Returns the track with `track_id` in `playlist`, resolved for the read-back."""
        playlists = await self._library.playlists()
        tracks = await self._library.tracks(playlist, _count(playlists, playlist))
        for track in tracks:
            if track["id"] == track_id:
                return track
        raise ValueError(
            f"No track {track_id} is in the playlist {playlist}; music_playlist_tracks lists them."
        )


def _count(playlists: list[dict], name: str) -> int:
    """Returns how many songs the playlist `name` holds."""
    for playlist in playlists:
        if playlist["name"] == name:
            return playlist["count"]
    names = ", ".join(playlist["name"] for playlist in playlists) or "none"
    raise ValueError(f"No playlist is named {name}; the playlists are {names}.")


def _staged(action_id: str, owner: str, readback: str) -> str:
    """Returns the staging line that carries `action_id` and `readback`."""
    return _STAGED.format(id=action_id, owner=owner, readback=readback)


def _track_line(track: dict) -> str:
    """Returns one line naming a track and its id."""
    return (
        f"id:{track['id']} {track['name']} by {track['artist']}, from {track['album']}, "
        f"{clock(track['duration'])}"
    )


def _playlist_line(playlist: dict) -> str:
    """Returns one line naming a playlist and its size."""
    smart = ", smart" if playlist["smart"] else ""
    return f"{playlist['name']}: {playlist['count']} songs{smart}"


def _device_line(device: dict) -> str:
    """Returns one line naming an AirPlay device and its state."""
    state = "selected" if device["selected"] else "off"
    if not device["available"]:
        state += ", unavailable"
    return f"{device['name']}: {state}"
