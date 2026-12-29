import asyncio
import json
import time
from collections.abc import Callable
from typing import Literal

from jarvis.mac.app_launcher import POLL_S
from jarvis.mac.now_playing import NowPlaying
from jarvis.mac.osa_runner import TIMEOUT_S
from jarvis.mac.scripted_app import ScriptedApp

STATE_MUSIC = """on run argv
  tell application id "com.apple.Music"
    set s to player state as text
    if s is "stopped" then return s
    return s & tab & (name of current track) & tab & (artist of current track) & tab & ¬
      (album of current track) & tab & (player position as text) & tab & ¬
      ((duration of current track) as text)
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
    """One media player: Music or Spotify.

    Both play, pause, toggle and skip. Music also takes the actions in `own_actions`, through
    `own_script`. A closed player stays closed for `now`, and for every action but `play`; the
    front goes back to the app that held it after a call that may take it.
    """

    def __init__(
        self,
        app: ScriptedApp,
        state: str,
        settings: str,
        own_script: str = "",
        own_actions: tuple[str, ...] = (),
        poll_s: float = POLL_S,
        deadline_s: float = TIMEOUT_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        """Binds the scripts of one player.

        Args:
            app: The player.
            state: The AppleScript that returns its state and track as one tab-separated line.
            settings: The JXA that writes the settings given as one JSON argv.
            own_script: The AppleScript of the actions only this player takes.
            own_actions: Those actions.
            poll_s: Seconds between two reads while an action takes hold.
            deadline_s: The most an action is waited for.
            clock: Returns monotonic seconds.
        """
        self._app = app
        self._kind = app.name.lower()
        self._state = state
        self._settings = settings
        self._own_script = own_script
        self._own_actions = own_actions
        self._poll_s = poll_s
        self._deadline_s = deadline_s
        self._clock = clock

    async def now(self) -> NowPlaying:
        """Returns the player's state and current track, or `stopped` for a closed app."""
        if not await self._app.running():
            return NowPlaying(app=self._kind, state="stopped")
        return _record(self._kind, await self._app.run(self._state))

    async def act(self, action: Action) -> NowPlaying:
        """Sends `action` and returns the state once it shows the action.

        `play` starts a closed app hidden. The state is read until it shows `playing`, `paused`,
        `stopped`, `rewinding`, `fast forwarding` or a new title, or until the deadline.
        """
        if action != "play" and not await self._app.running():
            return NowPlaying(app=self._kind, state="stopped")
        async with self._app.visit():
            start = await self.now()
            script = (
                self._own_script
                if action in self._own_actions
                else ACT.format(bundle=self._app.bundle)
            )
            await self._app.run(script, action)
            return await self._settled(action, start)

    async def set(
        self,
        volume: int | None = None,
        shuffle: bool | None = None,
        repeat: str | bool | None = None,
        position_s: float | None = None,
        mute: bool | None = None,
    ) -> NowPlaying:
        """Writes the settings given, starting a closed app hidden, and returns the state after.

        `volume` is 0 to 100. `mute` is Music's mute switch. Music's `repeat` is "off", "one"
        or "all"; Spotify's is a boolean. `position_s` is seconds into the current track. A
        field left None keeps its value.
        """
        fields = json.dumps(
            {
                "volume": volume,
                "shuffle": shuffle,
                "repeat": repeat,
                "position": position_s,
                "mute": mute,
            }
        )
        async with self._app.visit():
            await self._app.run(self._settings, fields, jxa=True)
            return await self.now()

    async def _settled(self, action: Action, start: NowPlaying) -> NowPlaying:
        end = self._clock() + self._deadline_s
        while True:
            record = await self.now()
            if _shows(action, start, record) or self._clock() >= end:
                return record
            await asyncio.sleep(self._poll_s)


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
