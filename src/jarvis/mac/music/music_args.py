"""The arguments of the Music tools."""

from typing import Literal

from pydantic import Field

from jarvis.tools import SHOWN, Args

TRACK_IDS = "The tracks' ids, as music_search wrote them after `id:`."


class Control(Args):
    """One playback action."""

    action: Literal[
        "play",
        "pause",
        "next",
        "previous",
        "stop",
        "resume",
        "rewind",
        "fast_forward",
        "back_track",
    ] = Field(description="What to do in Music.")


class Settings(Args):
    """The settings to write."""

    volume: int = Field(None, ge=0, le=100, description="The volume, 0 to 100.")
    mute: bool = Field(None, description="True mutes Music; false unmutes it.")
    shuffle: bool = Field(None, description="Shuffle on when true, off when false.")
    repeat: Literal["off", "one", "all"] = Field(
        None, description="What Music repeats: off, the one track, or the whole list."
    )
    position_s: float = Field(
        None, ge=0, description="How far into the current track to move, in seconds."
    )


class Search(Args):
    """What to look for in the library."""

    query: str = Field(description="The name to search for.")
    kind: Literal["songs", "albums", "artists", "all"] = Field(
        "songs", description="What to search: songs, albums, artists, or all of them."
    )
    n: int = Field(
        20,
        ge=1,
        le=200,
        description="How many results to list, up to 200.",
        json_schema_extra=SHOWN,
    )


class Play(Args):
    """What to play: a track, a playlist or an album."""

    track_id: str = Field("", description="The track's id, as music_search wrote it after `id:`.")
    playlist: str = Field("", description="The playlist's name.")
    album: str = Field("", description="An album's name in the library, for example 'Blue'.")
    artist: str = Field("", description="The album's artist, for when two albums share a name.")
    shuffle: bool = Field(None, description="Shuffle the playlist when true.")


class Playlist(Args):
    """A playlist named by `name`."""

    name: str = Field(description="The playlist's name.")


class NewPlaylist(Args):
    """A playlist to create."""

    name: str = Field(description="The new playlist's name.")


class Rename(Args):
    """A new name for a playlist."""

    name: str = Field(description="The playlist's name now.")
    new_name: str = Field(description="The new name.")


class PlaylistTracks(Args):
    """A playlist to list."""

    playlist: str = Field(description="The playlist's name.")
    n: int = Field(
        20,
        ge=1,
        le=200,
        description="How many tracks to list, up to 200.",
        json_schema_extra=SHOWN,
    )


class AddTracks(Args):
    """Tracks for a playlist."""

    playlist: str = Field(description="The playlist's name.")
    track_ids: list[str] = Field(description=TRACK_IDS)


class RemoveTrack(Args):
    """A track to take out of a playlist."""

    playlist: str = Field(description="The playlist's name.")
    track_id: str = Field(description="The track's id, as music_playlist_tracks wrote it.")


class Rate(Args):
    """The marks of a track."""

    track_id: str = Field("", description="The track's id; the current track when left out.")
    favorited: bool = Field(None, description="Favorite the track when true.")
    disliked: bool = Field(None, description="Dislike the track when true.")
    rating: int = Field(None, ge=0, le=100, description="Music's rating, 0 to 100.")


class Airplay(Args):
    """The devices to play through."""

    select: list[str] = Field(None, description="The AirPlay devices to play through.")


class Equalizer(Args):
    """The equalizer's preset and switch."""

    preset: str = Field(None, description="The equalizer preset's name.")
    enabled: bool = Field(None, description="The equalizer on when true.")
