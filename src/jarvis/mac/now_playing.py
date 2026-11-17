from typing import Literal

from pydantic import BaseModel


class NowPlaying(BaseModel):
    """What one player holds.

    `state` is the player's state: `stopped`, `playing`, `paused`, `fast forwarding` or
    `rewinding`. `title`, `artist` and `album` are text the track's creator wrote, empty while
    nothing plays. `url` is Spotify's `spotify url` of the track, its URI. `position_s` and
    `duration_s` are seconds. Spotify fills `album_artist`, `track_number`, `disc_number`,
    `played_count`, `artwork_url`, `starred`, `repeating_enabled` and `shuffling_enabled`;
    each stays empty, 0 or None where Spotify answers none.
    """

    app: Literal["spotify", "music"]
    state: Literal["stopped", "playing", "paused", "fast forwarding", "rewinding"]
    title: str = ""
    artist: str = ""
    album: str = ""
    url: str = ""
    position_s: float = 0.0
    duration_s: float = 0.0
    album_artist: str = ""
    track_number: int = 0
    disc_number: int = 0
    played_count: int = 0
    artwork_url: str = ""
    starred: bool | None = None
    repeating_enabled: bool | None = None
    shuffling_enabled: bool | None = None


def playing_line(record: NowPlaying) -> str:
    """Returns one line on what the player holds."""
    if record.state == "stopped":
        return f"Nothing plays in {record.app.title()}."
    return (
        f"{record.title} by {record.artist}, from {record.album}: {record.state}, "
        f"{clock(record.position_s)} of {clock(record.duration_s)}."
    )


def detail_line(record: NowPlaying) -> str:
    """Returns the Spotify track's URI and details as one line, empty while nothing plays."""
    if record.state == "stopped":
        return ""
    parts = [f"URI {record.url}"] if record.url else []
    if record.album_artist:
        parts.append(f"album artist {record.album_artist}")
    if record.track_number:
        parts.append(f"track {record.track_number}, disc {record.disc_number}")
    if record.played_count:
        parts.append(f"played {record.played_count} times")
    if record.starred is not None:
        parts.append("starred" if record.starred else "unstarred")
    if record.repeating_enabled is not None:
        parts.append(f"repeating {'available' if record.repeating_enabled else 'unavailable'}")
    if record.shuffling_enabled is not None:
        parts.append(f"shuffling {'available' if record.shuffling_enabled else 'unavailable'}")
    if record.artwork_url:
        parts.append(f"artwork {record.artwork_url}")
    return "; ".join(parts)


def clock(seconds: float) -> str:
    """Returns `seconds` as minutes and a two-digit count of seconds."""
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}:{rest:02d}"
