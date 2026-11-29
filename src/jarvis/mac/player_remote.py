import asyncio
import json
import time
from collections.abc import Callable
from typing import Literal

from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.now_playing import NowPlaying
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

BUNDLES = {"spotify": "com.spotify.client", "music": "com.apple.Music"}
NAMES = {"spotify": "Spotify", "music": "Music"}
STATE_MUSIC = """on run argv
  tell application id "com.apple.Music"
    set s to player state as text
    if s is "stopped" then return s
    return s & tab & (name of current track) & tab & (artist of current track) & tab & ¬
      (album of current track) & tab & (player position as text) & tab & ¬
      ((duration of current track) as text)
  end tell
end run"""
STATE_SPOTIFY = """on run argv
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
ACT = """on run argv
  tell application id "{bundle}"
    if (item 1 of argv) is "play" then
      play
    else if (item 1 of argv) is "pause" then
      pause
    else if (item 1 of argv) is "playpause" then
      playpause
    else if (item 1 of argv) is "next" then
      next track
    else if (item 1 of argv) is "previous" then
      previous track
    end if
  end tell
end run"""
MUSIC_ACT = """on run argv
  tell application id "com.apple.Music"
    if (item 1 of argv) is "stop" then
      stop
    else if (item 1 of argv) is "resume" then
      resume
    else if (item 1 of argv) is "rewind" then
      rewind
    else if (item 1 of argv) is "fast_forward" then
      fast forward
    else if (item 1 of argv) is "back_track" then
      back track
    end if
  end tell
end run"""
MUSIC_ONLY = ("stop", "resume", "rewind", "fast_forward", "back_track")
SETTINGS_MUSIC = """function run(a){const app=Application("com.apple.Music");
const s=JSON.parse(a[0]);
if(s.volume!==null)app.soundVolume=s.volume;
if(s.shuffle!==null)app.shuffleEnabled=s.shuffle;
if(s.repeat!==null)app.songRepeat=s.repeat;
if(s.position!==null)app.playerPosition=s.position;
if(s.mute!==null)app.mute=s.mute;
return "ok"}"""
SETTINGS_SPOTIFY = """function run(a){const app=Application("com.spotify.client");
const s=JSON.parse(a[0]);
if(s.volume!==null)app.soundVolume=s.volume;
if(s.shuffle!==null)app.shuffling=s.shuffle;
if(s.repeat!==null)app.repeating=s.repeat;
if(s.position!==null)app.playerPosition=s.position;
return "ok"}"""
STATES = {"music": STATE_MUSIC, "spotify": STATE_SPOTIFY}
SETTINGS = {"music": SETTINGS_MUSIC, "spotify": SETTINGS_SPOTIFY}
Action = Literal[
    "play",
    "pause",
    "playpause",
    "next",
    "previous",
    "stop",
    "resume",
    "rewind",
    "fast_forward",
    "back_track",
]


class PlayerRemote:
    """Plays, pauses and skips in both; Music adds stop, resume, rewind, fast-forward, back track.

    `now(app)` reads the player only while the app runs and reports `stopped` for a closed
    app. `act(app, action)` launches a closed app hidden for `play`, then sends the action;
    the other actions on a closed app report that nothing plays. `act` reads the player every
    `poll_s` seconds until the state shows the action (`playing`, `paused`, `stopped`,
    `rewinding`, `fast forwarding`, or a new title for `next` and `previous`) or `deadline_s`
    seconds pass, and returns that read. `set` writes the volume, mute, shuffle, repeat and
    position given, launching a closed app hidden, and returns the state after. When the
    player came in front, the front goes back to the app
    that held it (`FocusKeeper`). Every script is a module constant run through `OsaRunner`;
    the settings scripts are JXA and take their fields as one JSON argv.
    """

    def __init__(
        self,
        runner: OsaRunner,
        launcher: AppLauncher,
        keeper: FocusKeeper,
        poll_s: float,
        deadline_s: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._runner = runner
        self._launcher = launcher
        self._keeper = keeper
        self._poll_s = poll_s
        self._deadline_s = deadline_s
        self._clock = clock

    async def now(self, app: Literal["spotify", "music"]) -> NowPlaying:
        """Returns the player's state and current track, or `stopped` for a closed app."""
        if not await self._launcher.running(BUNDLES[app]):
            return NowPlaying(app=app, state="stopped")
        return _record(app, await self._script(app, STATES[app]))

    async def act(self, app: Literal["spotify", "music"], action: Action) -> NowPlaying:
        """Sends `action` to the player and returns the state it shows afterwards."""
        if app == "spotify" and action in MUSIC_ONLY:
            raise ValueError("Spotify takes play, pause, playpause, next and previous.")
        before = await self._keeper.front()
        try:
            if not await self._launcher.running(BUNDLES[app]):
                if action != "play":
                    return NowPlaying(app=app, state="stopped")
                if not await self._launcher.ensure(BUNDLES[app]):
                    raise AccessError(
                        f"{NAMES[app]} is still starting; the request can run again in a moment."
                    )
            start = await self.now(app)
            await self._script(
                app, MUSIC_ACT if action in MUSIC_ONLY else _filled(ACT, app), action
            )
            record = await self._settled(app, action, start)
        finally:
            await self._keeper.restore(before, BUNDLES[app])
        return record

    async def set(
        self,
        app: Literal["spotify", "music"],
        volume: int | None = None,
        shuffle: bool | None = None,
        repeat: str | bool | None = None,
        position_s: float | None = None,
        mute: bool | None = None,
    ) -> NowPlaying:
        """Writes the settings given and returns the state after.

        `volume` is 0 to 100. `mute` is Music's mute switch. Music's `repeat` is "off", "one"
        or "all"; Spotify's is a boolean. `position_s` is seconds into the current track. A
        field left None keeps its value.
        """
        before = await self._keeper.front()
        try:
            if not await self._launcher.running(BUNDLES[app]):
                if not await self._launcher.ensure(BUNDLES[app]):
                    raise AccessError(
                        f"{NAMES[app]} is still starting; the request can run again in a moment."
                    )
            fields = json.dumps(
                {
                    "volume": volume,
                    "shuffle": shuffle,
                    "repeat": repeat,
                    "position": position_s,
                    "mute": mute,
                }
            )
            await self._script(app, SETTINGS[app], fields, jxa=True)
            record = await self.now(app)
        finally:
            await self._keeper.restore(before, BUNDLES[app])
        return record

    async def _settled(
        self,
        app: Literal["spotify", "music"],
        action: Action,
        start: NowPlaying,
    ) -> NowPlaying:
        end = self._clock() + self._deadline_s
        while True:
            record = await self.now(app)
            if _shows(action, start, record) or self._clock() >= end:
                return record
            await asyncio.sleep(self._poll_s)

    async def _script(
        self,
        app: Literal["spotify", "music"],
        script: str,
        *args: str,
        jxa: bool = False,
    ) -> str:
        try:
            if jxa:
                return await self._runner.jxa(script, *args)
            return await self._runner.applescript(script, *args)
        except OsaError as error:
            if "-1743" in str(error):
                raise AccessError(
                    f"Automation of {NAMES[app]} for Terminal is off; the owner turns it on "
                    "in System Settings, Privacy & Security, Automation."
                ) from error
            raise


def _filled(template: str, app: Literal["spotify", "music"]) -> str:
    return template.format(bundle=BUNDLES[app])


def _shows(action: Action, start: NowPlaying, record: NowPlaying) -> bool:
    if action == "stop":
        return record.state == "stopped"
    if action == "resume":
        return record.state == "playing"
    if action == "rewind":
        return record.state == "rewinding"
    if action == "fast_forward":
        return record.state == "fast forwarding"
    if action == "back_track":
        return True
    if action == "play":
        return record.state == "playing"
    if action == "pause":
        return record.state == "paused"
    if action == "playpause":
        return record.state != start.state
    return record.title != start.title


def _record(app: Literal["spotify", "music"], reply: str) -> NowPlaying:
    fields = reply.split("\t")
    if len(fields) == 1:
        return NowPlaying(app=app, state=fields[0])
    state, title, artist, album, position, duration, *extra = fields
    url, starred, album_artist, track, disc, played, artwork, repeating, shuffling = (
        extra + [""] * 9
    )[:9]
    return NowPlaying(
        app=app,
        state=state,
        title=title,
        artist=artist,
        album=album,
        url=url,
        position_s=float(position),
        duration_s=float(duration) / 1000 if app == "spotify" else float(duration),
        album_artist=_text(album_artist),
        track_number=_count(track),
        disc_number=_count(disc),
        played_count=_count(played),
        artwork_url=_text(artwork),
        starred=_flag(starred),
        repeating_enabled=_flag(repeating),
        shuffling_enabled=_flag(shuffling),
    )


def _flag(value: str) -> bool | None:
    """Returns the boolean AppleScript text `value` holds, None for any other text."""
    return {"true": True, "false": False}.get(value)


def _count(value: str) -> int:
    """Returns the integer AppleScript text `value` holds, 0 for any other text."""
    return int(value) if value.isdigit() else 0


def _text(value: str) -> str:
    """Returns `value`, empty for AppleScript's `missing value`."""
    return "" if value == "missing value" else value
