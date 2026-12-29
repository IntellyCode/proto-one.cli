"""The Apple Music tools: playback, settings, library, playlists, ratings and EQ."""

from jarvis.mac.music.music_args import (
    AddTracks,
    Airplay,
    Control,
    Equalizer,
    NewPlaylist,
    Play,
    Playlist,
    PlaylistTracks,
    Rate,
    RemoveTrack,
    Rename,
    Search,
    Settings,
)
from jarvis.mac.music.music_library import MusicLibrary
from jarvis.mac.now_playing import clock, playing_line
from jarvis.mac.player_remote import PlayerRemote
from jarvis.tools import Act, Tool
from jarvis.tools.reply import EMPTY_SCHEMA


class MusicTools:
    """The Apple Music tools.

    `music_playlist_remove` and `music_playlist_delete` resolve the item and answer with a line
    naming what left.
    """

    def __init__(self, player: PlayerRemote, library: MusicLibrary):
        self._player = player
        self._library = library

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the Music tools."""
        return [
            Tool(
                "music_now_playing",
                "Says what plays in Music.\n"
                "\n"
                "- The answer holds the track, its artist and album, the position and the length.\n"
                "- It answers 'Nothing plays in Music.' while Music is stopped.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._now_playing,
                reads=True,
            ),
            Tool(
                "music_control",
                "Plays, pauses, stops, resumes, skips to the next or previous track, restarts the "
                "track "
                "(`back_track`), rewinds or fast-forwards in Music.\n"
                "\n"
                "- It answers with the state after the action.",
                Control,
                Act.CHANGE,
                self._control,
            ),
            Tool(
                "music_set",
                "Sets Music's volume, mute, shuffle switch, repeat mode and playback position.\n"
                "\n"
                "- A value left out keeps its own.\n"
                "- It answers with the state after the change.",
                Settings,
                Act.CHANGE,
                self._set,
            ),
            Tool(
                "music_search",
                "Searches the Music library by name for songs, albums or artists.\n"
                "\n"
                "- Each line carries the track's `id:<id>`, which `music_play` and "
                "`music_playlist_add` "
                "take.\n"
                "- Songs queue through a playlist: `music_playlist_add`, then `music_play` on the "
                "playlist.",
                Search,
                Act.LOOK,
                self._search,
                reads=True,
            ),
            Tool(
                "music_play",
                "Plays a track, a playlist or an album in Music.\n"
                "\n"
                "- Give one of `track_id`, `playlist` and `album`; `track_id` is the id "
                "`music_search` "
                "gave.\n"
                "- An album plays in track order through the playlist 'Album queue', on shuffle "
                "when "
                "asked.\n"
                "- It answers with the state after the change.",
                Play,
                Act.CHANGE,
                self._play,
            ),
            Tool(
                "music_playlists",
                "Lists the Music playlists with their names and the number of songs each holds.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._playlists,
                reads=True,
            ),
            Tool(
                "music_playlist_tracks",
                "Lists the tracks of a Music playlist with their ids.\n"
                "\n"
                "- `music_play` takes an id and `music_playlist_remove` removes it.",
                PlaylistTracks,
                Act.LOOK,
                self._playlist_tracks,
                reads=True,
            ),
            Tool(
                "music_playlist_create",
                "Creates a Music playlist with the name given.\n"
                "\n"
                "- A playlist that carries the name already is kept as it is.",
                NewPlaylist,
                Act.CHANGE,
                self._playlist_create,
            ),
            Tool(
                "music_playlist_rename",
                "Renames a Music playlist.",
                Rename,
                Act.CHANGE,
                self._playlist_rename,
            ),
            Tool(
                "music_playlist_add",
                "Adds tracks to a Music playlist by the ids `music_search` gave.\n"
                "\n"
                "- It answers with how many tracks it added.",
                AddTracks,
                Act.CHANGE,
                self._playlist_add,
            ),
            Tool(
                "music_playlist_remove",
                "Removes a track from a Music playlist.\n\n- The track stays in the library.",
                RemoveTrack,
                Act.JUDGED,
                self._playlist_remove,
            ),
            Tool(
                "music_playlist_delete",
                "Deletes a Music playlist.\n\n- Its songs stay in the library.",
                Playlist,
                Act.JUDGED,
                self._playlist_delete,
            ),
            Tool(
                "music_rate",
                "Marks the current track, or the track with the id given, as favorited, disliked "
                "or "
                "rated.\n"
                "\n"
                "- A rating runs from 0 to 100, Music's own scale.\n"
                "- A value left out keeps its own.",
                Rate,
                Act.CHANGE,
                self._rate,
            ),
            Tool(
                "music_airplay",
                "Lists Music's AirPlay devices with the one that plays selected.\n"
                "\n"
                "- Device names given make those devices the selected ones.",
                Airplay,
                Act.CHANGE,
                self._airplay,
            ),
            Tool(
                "music_eq",
                "Sets Music's equalizer preset and on-off switch.\n"
                "\n"
                "- It answers with the equalizer state after the change.",
                Equalizer,
                Act.CHANGE,
                self._eq,
            ),
        ]

    async def _now_playing(self, args: dict) -> str:
        return playing_line(await self._player.now())

    async def _control(self, args: Control) -> str:
        return playing_line(await self._player.act(args.action))

    async def _set(self, args: Settings) -> str:
        return playing_line(await self._player.set(**args.model_dump()))

    async def _search(self, args: Search) -> str:
        tracks = await self._library.search(args.query, args.kind, args.n)
        if not tracks:
            return f"Nothing in the Music library matches {args.query}."
        return "\n".join(_track_line(track) for track in tracks)

    async def _play(self, args: Play) -> str:
        if sum(map(bool, (args.track_id, args.playlist, args.album))) != 1:
            raise ValueError("Give one of track_id, playlist and album.")
        if args.track_id:
            await self._library.play_track(args.track_id)
        elif args.playlist:
            await self._library.play_playlist(args.playlist, args.shuffle)
        else:
            await self._library.play_album(args.album, args.artist, args.shuffle)
        return playing_line(await self._player.now())

    async def _playlists(self, args: dict) -> str:
        playlists = await self._library.playlists()
        if not playlists:
            return "The Music library holds no playlists."
        return "\n".join(_playlist_line(playlist) for playlist in playlists)

    async def _playlist_tracks(self, args: PlaylistTracks) -> str:
        tracks = await self._library.tracks(args.playlist, args.n)
        if not tracks:
            return f"The playlist {args.playlist} holds no tracks."
        return "\n".join(_track_line(track) for track in tracks)

    async def _playlist_create(self, args: NewPlaylist) -> str:
        await self._library.create_playlist(args.name)
        return f"Playlist {args.name} is ready."

    async def _playlist_rename(self, args: Rename) -> str:
        await self._library.rename_playlist(args.name, args.new_name)
        return f"Renamed the playlist {args.name} to {args.new_name}."

    async def _playlist_add(self, args: AddTracks) -> str:
        await self._library.add_to_playlist(args.playlist, args.track_ids)
        return f"Added {len(args.track_ids)} tracks to the playlist {args.playlist}."

    async def _playlist_remove(self, args: RemoveTrack) -> str:
        track = await self._track(args.playlist, args.track_id)
        await self._library.remove_from_playlist(args.playlist, args.track_id)
        return f"Removed «{track['name']}» by {track['artist']} from the playlist {args.playlist}."

    async def _playlist_delete(self, args: Playlist) -> str:
        count = _count(await self._library.playlists(), args.name)
        await self._library.delete_playlist(args.name)
        return f"Deleted the playlist {args.name} with {count} songs."

    async def _rate(self, args: Rate) -> str:
        track_id = args.track_id or None
        await self._library.rate(track_id, args.favorited, args.disliked, args.rating)
        return f"Marked {track_id or 'the current track'}."

    async def _airplay(self, args: Airplay) -> str:
        devices = await self._library.airplay(args.select)
        if not devices:
            return "Music lists no AirPlay devices."
        return "\n".join(_device_line(device) for device in devices)

    async def _eq(self, args: Equalizer) -> str:
        return await self._library.eq(args.preset, args.enabled)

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
