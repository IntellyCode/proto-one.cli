import json
from pathlib import Path
from typing import Literal

from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

BUNDLE = "com.apple.Music"
AREAS = {"songs": "names", "albums": "albums", "artists": "artists", "all": "all"}
STARTING = "Music is still starting; the request can run again in a moment."

SEARCH = """function run(a){const app=Application("com.apple.Music");
const found=app.search(app.libraryPlaylists[0],{for:a[0],only:a[1]});const out=[];
for(let i=0;i<found.length&&i<parseInt(a[2]);i++){const t=found[i];out.push(
{id:String(t.persistentID()),name:String(t.name()),artist:String(t.artist()),album:String(t.album()),duration:Number(t.duration())})}
return JSON.stringify(out)}"""
PLAY_TRACK = """function run(a){const app=Application("com.apple.Music");
const t=app.tracks.whose({persistentID:a[0]});
if(!t.length)throw new Error("NO_TRACK");
app.play(t[0]);return "ok"}"""
PLAY_PLAYLIST = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw new Error("NO_PLAYLIST");
if(a[1]==="true")app.shuffleEnabled=true;
if(a[1]==="false")app.shuffleEnabled=false;
app.play(p[0]);return "ok"}"""
PLAY_ALBUM = """function run(a){const app=Application("com.apple.Music");
const q=a[1]?{album:a[0],artist:a[1]}:{album:a[0]};
const found=app.libraryPlaylists[0].tracks.whose(q)();
if(!found.length)throw new Error("NO_ALBUM");
found.sort(function(x,y){return (x.discNumber()-y.discNumber())||
(x.trackNumber()-y.trackNumber())});
const lists=app.sources[0].userPlaylists;let pl=null;
if(a[4]){const own=lists.whose({persistentID:a[4]});if(own.length)pl=own[0];}
if(!pl){if(lists.whose({name:a[2]}).length)throw new Error("QUEUE_NAME_TAKEN");
app.make({new:"userPlaylist",withProperties:{name:a[2]}});
pl=lists.whose({name:a[2]})[0];}
const old=pl.tracks();for(let i=old.length-1;i>=0;i--){app.delete(old[i])}
for(let i=0;i<found.length;i++){app.duplicate(found[i],{to:pl})}
if(a[3]==="true")app.shuffleEnabled=true;
if(a[3]==="false")app.shuffleEnabled=false;
app.play(pl);return JSON.stringify({count:found.length,id:pl.persistentID()})}"""
PLAYLISTS = """function run(a){const app=Application("com.apple.Music");
const all=app.sources[0].userPlaylists();const out=[];
for(let i=0;i<all.length;i++){const p=all[i];out.push(
{name:String(p.name()),count:Number(p.tracks.length),smart:Boolean(p.smart())})}
return JSON.stringify(out)}"""
PLAYLIST_NAMES = """function run(a){const app=Application("com.apple.Music");
return JSON.stringify(app.sources[0].userPlaylists().map(function(p){return String(p.name())}))}"""
TRACKS = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw new Error("NO_PLAYLIST");
const all=p[0].tracks();const out=[];
for(let i=0;i<all.length&&i<parseInt(a[1]);i++){const t=all[i];out.push(
{id:String(t.persistentID()),name:String(t.name()),artist:String(t.artist()),album:String(t.album()),duration:Number(t.duration())})}
return JSON.stringify(out)}"""
CREATE_PLAYLIST = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(p.length)return "ok";
app.make({new:"userPlaylist",withProperties:{name:a[0]}});return "ok"}"""
RENAME_PLAYLIST = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw new Error("NO_PLAYLIST");
p[0].name=a[1];return "ok"}"""
ADD_TO_PLAYLIST = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw new Error("NO_PLAYLIST");
const ids=JSON.parse(a[1]);
for(let i=0;i<ids.length;i++){const t=app.tracks.whose({persistentID:ids[i]});
if(!t.length)throw new Error("NO_TRACK");app.duplicate(t[0],{to:p[0]})}
return "ok"}"""
REMOVE_FROM_PLAYLIST = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw new Error("NO_PLAYLIST");
const t=p[0].tracks.whose({persistentID:a[1]});
if(!t.length)throw new Error("NO_TRACK");
app.delete(t[0]);return "ok"}"""
DELETE_PLAYLIST = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw new Error("NO_PLAYLIST");
app.delete(p[0]);return "ok"}"""
RATE = """function run(a){const app=Application("com.apple.Music");let t=null;
if(a[0]===""){if(app.playerState()==="stopped")throw new Error("NO_TRACK");t=app.currentTrack()}
else{const found=app.tracks.whose({persistentID:a[0]});
if(!found.length)throw new Error("NO_TRACK");t=found[0]}
if(a[1]==="true")t.favorited=true;
if(a[1]==="false")t.favorited=false;
if(a[2]==="true")t.disliked=true;
if(a[2]==="false")t.disliked=false;
if(a[3]!=="")t.rating=parseInt(a[3]);
return "ok"}"""
AIRPLAY_LIST = """function run(a){const app=Application("com.apple.Music");
const all=app.airplayDevices();const out=[];
for(let i=0;i<all.length;i++){const d=all[i];out.push(
{name:String(d.name()),selected:Boolean(d.selected()),available:Boolean(d.available())})}
return JSON.stringify(out)}"""
DEVICE_NAMES = """function run(a){const app=Application("com.apple.Music");
return JSON.stringify(app.airplayDevices().map(function(d){return String(d.name())}))}"""
AIRPLAY_SELECT = """function run(a){const app=Application("com.apple.Music");
const all=app.airplayDevices();const names=JSON.parse(a[0]);const picked=[];
for(let i=0;i<names.length;i++){let found=null;
for(let j=0;j<all.length;j++){if(String(all[j].name())===names[i])found=all[j]}
if(!found)throw new Error("NO_DEVICE");picked.push(found)}
app.currentAirplayDevices=picked;return "ok"}"""
EQ = """function run(a){const app=Application("com.apple.Music");
if(a[0]!==""){const p=app.eqPresets.whose({name:a[0]});
if(!p.length)throw new Error("NO_PRESET");app.currentEQPreset=p[0]}
if(a[1]==="true")app.eqEnabled=true;
if(a[1]==="false")app.eqEnabled=false;
const cur=app.currentEQPreset;return JSON.stringify(
{preset:String(cur.name()),enabled:Boolean(app.eqEnabled())})}"""
PRESET_NAMES = """function run(a){const app=Application("com.apple.Music");
return JSON.stringify(app.eqPresets().map(function(p){return String(p.name())}))}"""

TIMEOUT_S = 60.0
"""The longest one Music library call takes, in seconds."""


class MusicLibrary:
    """The Music library through JXA: search, playback, playlists, ratings, AirPlay and EQ.

    Every call starts a closed Music hidden, raising `AccessError` when it misses its start
    deadline, restores the front to the app that held it, and ends within `timeout_s` seconds.
    A script that meets a missing playlist, track, album, device or preset answers `ValueError`
    with the names that exist. Albums play through the playlist `queue_name`, which the first
    album creates; its persistent id lives in `queue_file`, and the queue empties only a playlist
    with that id. Structured replies arrive as JSON.
    """

    def __init__(
        self,
        runner: OsaRunner,
        launcher: AppLauncher,
        keeper: FocusKeeper,
        timeout_s: float,
        queue_name: str,
        queue_file: Path,
    ):
        self._runner = runner
        self._launcher = launcher
        self._keeper = keeper
        self._timeout_s = timeout_s
        self._queue_name = queue_name
        self._queue_file = queue_file

    async def search(
        self,
        query: str,
        kind: Literal["songs", "albums", "artists", "all"],
        n: int,
    ) -> list[dict]:
        """Returns up to `n` tracks matching `query` in `kind`, each with id and track fields."""
        reply = await self._call(SEARCH, query, AREAS[kind], str(n))
        return json.loads(reply)

    async def play_track(self, track_id: str):
        """Plays the track carrying the persistent id `track_id`."""
        await self._call(PLAY_TRACK, track_id)

    async def play_playlist(self, name: str, shuffle: bool | None = None):
        """Plays the playlist `name`, with shuffling set as `shuffle` says when it is given."""
        await self._call(PLAY_PLAYLIST, name, _flag(shuffle))

    async def play_album(self, album: str, artist: str = "", shuffle: bool | None = None) -> int:
        """Plays `album`, by `artist` when given, in disc and track order, and returns its size.

        `shuffle` sets shuffling as given.
        """
        known = self._queue_id()
        reply = json.loads(
            await self._call(PLAY_ALBUM, album, artist, self._queue_name, _flag(shuffle), known)
        )
        if reply["id"] != known:
            self._queue_file.write_text(
                json.dumps({"persistent_id": reply["id"]}), encoding="utf-8"
            )
        return int(reply["count"])

    async def playlists(self) -> list[dict]:
        """Returns every playlist of the library: name, count, smart."""
        return json.loads(await self._call(PLAYLISTS))

    async def tracks(self, playlist: str, n: int) -> list[dict]:
        """Returns up to `n` tracks of `playlist`: id, name, artist, album, duration."""
        return json.loads(await self._call(TRACKS, playlist, str(n)))

    async def create_playlist(self, name: str):
        """Creates a playlist named `name`, and keeps an existing playlist of that name."""
        await self._call(CREATE_PLAYLIST, name)

    async def rename_playlist(self, name: str, new_name: str):
        """Renames the playlist `name` to `new_name`."""
        await self._call(RENAME_PLAYLIST, name, new_name)

    async def add_to_playlist(self, playlist: str, track_ids: list[str]):
        """Adds the tracks with `track_ids` to `playlist`."""
        await self._call(ADD_TO_PLAYLIST, playlist, json.dumps(track_ids))

    async def remove_from_playlist(self, playlist: str, track_id: str):
        """Removes the track `track_id` from `playlist`, keeping it in the library."""
        await self._call(REMOVE_FROM_PLAYLIST, playlist, track_id)

    async def delete_playlist(self, name: str):
        """Deletes the playlist `name`, keeping its tracks in the library."""
        await self._call(DELETE_PLAYLIST, name)

    async def rate(
        self,
        track_id: str | None = None,
        favorited: bool | None = None,
        disliked: bool | None = None,
        rating: int | None = None,
    ):
        """Marks the track `track_id`, or the current track for None, as given.

        `rating` is Music's own 0 to 100 scale. A field left None keeps its value.
        """
        await self._call(
            RATE,
            track_id or "",
            _flag(favorited),
            _flag(disliked),
            "" if rating is None else str(rating),
        )

    async def airplay(self, select: list[str] | None = None) -> list[dict]:
        """Returns every AirPlay device: name, selected, available.

        With `select`, the named devices become the selected ones first.
        """
        if select is not None:
            await self._call(AIRPLAY_SELECT, json.dumps(select))
        return json.loads(await self._call(AIRPLAY_LIST))

    async def eq(self, preset: str | None = None, enabled: bool | None = None) -> str:
        """Sets the equalizer preset and switch as given, and returns the state after."""
        reply = await self._call(EQ, preset or "", _flag(enabled))
        record = json.loads(reply)
        state = "on" if record["enabled"] else "off"
        return f"Equalizer {state}, preset {record['preset']}."

    async def _call(self, script: str, *args: str) -> str:
        before = await self._keeper.front()
        try:
            if not await self._launcher.ensure(BUNDLE):
                raise AccessError(STARTING)
            return await self._runner.jxa(script, *args, timeout_s=self._timeout_s)
        except OsaError as error:
            await self._missing(error)
            if "-1743" in str(error):
                raise AccessError(
                    "Automation of Music for Terminal is off; the owner turns it on in System "
                    "Settings, Privacy & Security, Automation."
                ) from error
            raise
        finally:
            await self._keeper.restore(before, BUNDLE)

    async def _missing(self, error: OsaError):
        """Raises `ValueError` naming what exists when `error` reports a missing object."""
        text = str(error)
        if "NO_PLAYLIST" in text:
            names = await self._names(PLAYLIST_NAMES)
            raise ValueError(f"No playlist has that name; the playlists are {names}.") from error
        if "NO_TRACK" in text:
            raise ValueError(
                "No track has that id; music_search reads the ids of tracks."
            ) from error
        if "NO_ALBUM" in text:
            raise ValueError(
                "No album in the library has that name; music_search with kind albums lists "
                "the albums."
            ) from error
        if "QUEUE_NAME_TAKEN" in text:
            raise ValueError(
                f"A playlist named {self._queue_name} exists, and the album queue empties only "
                "the playlist it created itself; rename or delete that playlist, then play the "
                "album again."
            ) from error
        if "NO_DEVICE" in text:
            names = await self._names(DEVICE_NAMES)
            raise ValueError(
                f"No AirPlay device has that name; the devices are {names}."
            ) from error
        if "NO_PRESET" in text:
            names = await self._names(PRESET_NAMES)
            raise ValueError(
                f"No equalizer preset has that name; the presets are {names}."
            ) from error

    def _queue_id(self) -> str:
        """Returns the queue playlist's persistent id; a missing or damaged file gives ""."""
        try:
            stored = json.loads(self._queue_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return str(stored.get("persistent_id", "")) if isinstance(stored, dict) else ""

    async def _names(self, script: str) -> str:
        names = json.loads(await self._runner.jxa(script, timeout_s=self._timeout_s))
        return ", ".join(names) or "none"


def _flag(value: bool | None) -> str:
    return "" if value is None else "true" if value else "false"
