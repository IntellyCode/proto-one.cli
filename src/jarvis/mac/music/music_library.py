import json
from pathlib import Path
from typing import Literal

from jarvis.mac.scripted_app import ScriptedApp, flag

AREAS = {"songs": "names", "albums": "albums", "artists": "artists", "all": "all"}

NO_PLAYLIST = """function noPlaylist(app){const names=app.sources[0].userPlaylists().map(
function(p){return String(p.name())}).join(", ")||"none";
return new Error("JARVIS:No playlist has that name; the playlists are "+names+".")}
"""
NO_TRACK = """function noTrack(){return new Error(
"JARVIS:No track has that id; music_search reads the ids of tracks.")}
"""
SEARCH = """function run(a){const app=Application("com.apple.Music");
const found=app.search(app.libraryPlaylists[0],{for:a[0],only:a[1]});const out=[];
for(let i=0;i<found.length&&i<parseInt(a[2]);i++){const t=found[i];out.push(
{id:String(t.persistentID()),name:String(t.name()),artist:String(t.artist()),album:String(t.album()),duration:Number(t.duration())})}
return JSON.stringify(out)}"""
PLAY_TRACK = (
    NO_TRACK
    + """function run(a){const app=Application("com.apple.Music");
const t=app.tracks.whose({persistentID:a[0]});
if(!t.length)throw noTrack();
app.play(t[0]);return "ok"}"""
)
PLAY_PLAYLIST = (
    NO_PLAYLIST
    + """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw noPlaylist(app);
if(a[1]==="true")app.shuffleEnabled=true;
if(a[1]==="false")app.shuffleEnabled=false;
app.play(p[0]);return "ok"}"""
)
PLAY_ALBUM = """function run(a){const app=Application("com.apple.Music");
const q=a[1]?{album:a[0],artist:a[1]}:{album:a[0]};
const found=app.libraryPlaylists[0].tracks.whose(q)();
if(!found.length)throw new Error("JARVIS:No album in the library has that name; "+
"music_search with kind albums lists the albums.");
found.sort(function(x,y){return (x.discNumber()-y.discNumber())||
(x.trackNumber()-y.trackNumber())});
const lists=app.sources[0].userPlaylists;let pl=null;
if(a[4]){const own=lists.whose({persistentID:a[4]});if(own.length)pl=own[0];}
if(!pl){if(lists.whose({name:a[2]}).length)throw new Error("JARVIS:A playlist named "+a[2]+
" exists, and the album queue empties only the playlist it created itself; rename or delete "+
"that playlist, then play the album again.");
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
TRACKS = (
    NO_PLAYLIST
    + """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw noPlaylist(app);
const all=p[0].tracks();const out=[];
for(let i=0;i<all.length&&i<parseInt(a[1]);i++){const t=all[i];out.push(
{id:String(t.persistentID()),name:String(t.name()),artist:String(t.artist()),album:String(t.album()),duration:Number(t.duration())})}
return JSON.stringify(out)}"""
)
CREATE_PLAYLIST = """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(p.length)return "ok";
app.make({new:"userPlaylist",withProperties:{name:a[0]}});return "ok"}"""
RENAME_PLAYLIST = (
    NO_PLAYLIST
    + """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw noPlaylist(app);
p[0].name=a[1];return "ok"}"""
)
ADD_TO_PLAYLIST = (
    NO_PLAYLIST
    + """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw noPlaylist(app);
const found=JSON.parse(a[1]).map(function(id){const t=app.tracks.whose({persistentID:id});
if(!t.length)throw new Error("JARVIS:No track has the id "+id+
"; nothing was added. music_search reads the ids of tracks.");return t[0]});
found.forEach(function(t){app.duplicate(t,{to:p[0]})});return "ok"}"""
)
REMOVE_FROM_PLAYLIST = (
    NO_PLAYLIST
    + NO_TRACK
    + """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw noPlaylist(app);
const t=p[0].tracks.whose({persistentID:a[1]});
if(!t.length)throw noTrack();
app.delete(t[0]);return "ok"}"""
)
DELETE_PLAYLIST = (
    NO_PLAYLIST
    + """function run(a){const app=Application("com.apple.Music");
const p=app.playlists.whose({name:a[0]});
if(!p.length)throw noPlaylist(app);
app.delete(p[0]);return "ok"}"""
)
RATE = (
    NO_TRACK
    + """function run(a){const app=Application("com.apple.Music");let t=null;
if(a[0]===""){if(app.playerState()==="stopped")throw noTrack();t=app.currentTrack()}
else{const found=app.tracks.whose({persistentID:a[0]});
if(!found.length)throw noTrack();t=found[0]}
if(a[1]==="true")t.favorited=true;
if(a[1]==="false")t.favorited=false;
if(a[2]==="true")t.disliked=true;
if(a[2]==="false")t.disliked=false;
if(a[3]!=="")t.rating=parseInt(a[3]);
return "ok"}"""
)
AIRPLAY_LIST = """function run(a){const app=Application("com.apple.Music");
const all=app.airplayDevices();const out=[];
for(let i=0;i<all.length;i++){const d=all[i];out.push(
{name:String(d.name()),selected:Boolean(d.selected()),available:Boolean(d.available())})}
return JSON.stringify(out)}"""
AIRPLAY_SELECT = """function run(a){const app=Application("com.apple.Music");
const all=app.airplayDevices();const names=JSON.parse(a[0]);const picked=[];
for(let i=0;i<names.length;i++){let found=null;
for(let j=0;j<all.length;j++){if(String(all[j].name())===names[i])found=all[j]}
if(!found)throw new Error("JARVIS:No AirPlay device has that name; the devices are "+
(all.map(function(d){return String(d.name())}).join(", ")||"none")+".");picked.push(found)}
app.currentAirplayDevices=picked;return "ok"}"""
EQ = """function run(a){const app=Application("com.apple.Music");
if(a[0]!==""){const p=app.eqPresets.whose({name:a[0]});
if(!p.length)throw new Error("JARVIS:No equalizer preset has that name; the presets are "+
(app.eqPresets().map(function(p){return String(p.name())}).join(", ")||"none")+".");
app.currentEQPreset=p[0]}
if(a[1]==="true")app.eqEnabled=true;
if(a[1]==="false")app.eqEnabled=false;
const cur=app.currentEQPreset;return JSON.stringify(
{preset:String(cur.name()),enabled:Boolean(app.eqEnabled())})}"""

TIMEOUT_S = 60.0
"""The longest one Music library call takes, in seconds."""


class MusicLibrary:
    """The Music library through JXA: search, playback, playlists, ratings, AirPlay and EQ.

    Every call is one visit of the app and ends within `timeout_s` seconds. A script that meets a
    missing playlist, track, album, device or preset refuses with a sentence that names what
    exists. Albums play through the playlist `queue_name`, which the first album creates; its
    persistent id lives in `queue_file`, and the queue empties only a playlist with that id.
    Structured replies arrive as JSON.
    """

    def __init__(
        self,
        app: ScriptedApp,
        queue_name: str,
        queue_file: Path,
        timeout_s: float = TIMEOUT_S,
    ):
        self._app = app
        self._queue_name = queue_name
        self._queue_file = queue_file
        self._timeout_s = timeout_s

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
        await self._call(PLAY_PLAYLIST, name, flag(shuffle))

    async def play_album(self, album: str, artist: str = "", shuffle: bool | None = None) -> int:
        """Plays `album`, by `artist` when given, in disc and track order, and returns its size.

        `shuffle` sets shuffling as given.
        """
        known = self._queue_id()
        reply = json.loads(
            await self._call(PLAY_ALBUM, album, artist, self._queue_name, flag(shuffle), known)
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
            flag(favorited),
            flag(disliked),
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
        reply = await self._call(EQ, preset or "", flag(enabled))
        record = json.loads(reply)
        state = "on" if record["enabled"] else "off"
        return f"Equalizer {state}, preset {record['preset']}."

    async def _call(self, script: str, *args: str) -> str:
        async with self._app.visit():
            return await self._app.run(script, *args, jxa=True, timeout_s=self._timeout_s)

    def _queue_id(self) -> str:
        """Returns the queue playlist's persistent id; a missing or damaged file gives ""."""
        try:
            stored = json.loads(self._queue_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return str(stored.get("persistent_id", "")) if isinstance(stored, dict) else ""
