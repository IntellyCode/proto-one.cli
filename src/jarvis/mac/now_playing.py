from typing import Literal

from pydantic import BaseModel


class NowPlaying(BaseModel):
    """What one player holds.

    `state` is the player's state: `stopped`, `playing`, `paused`, `fast forwarding` or
    `rewinding`. `title`, `artist` and `album` are text the track's creator wrote, empty while
    nothing plays. `url` is Spotify's `spotify url` of the track. `position_s` and `duration_s`
    are seconds.
    """

    app: Literal["spotify", "music"]
    state: Literal["stopped", "playing", "paused", "fast forwarding", "rewinding"]
    title: str = ""
    artist: str = ""
    album: str = ""
    url: str = ""
    position_s: float = 0.0
    duration_s: float = 0.0


def playing_line(record: NowPlaying) -> str:
    """Returns one line on what the player holds."""
    if record.state == "stopped":
        return f"Nothing plays in {record.app.title()}."
    return (
        f"{record.title} by {record.artist}, from {record.album}: {record.state}, "
        f"{clock(record.position_s)} of {clock(record.duration_s)}."
    )


def clock(seconds: float) -> str:
    """Returns `seconds` as minutes and a two-digit count of seconds."""
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}:{rest:02d}"
