from collections.abc import Awaitable, Callable

from jarvis.mac.music_tools import MusicTools
from jarvis.mac.now_playing import NowPlaying

LINE = "So What by Miles Davis, from Kind of Blue: playing, 1:05 of 9:05."
TRACK = {
    "id": "t1",
    "name": "So What",
    "artist": "Miles Davis",
    "album": "Kind of Blue",
    "duration": 545.0,
}
RUNNING = {"name": "Running", "count": 2, "smart": False}
MIX = {"name": "Mix", "count": 5, "smart": True}


class FakePlayer:
    """Stand-in for `PlayerRemote` that records every call and reports a playing track."""

    def __init__(self):
        self.nows: list[str] = []
        self.actions: list[tuple[str, str]] = []
        self.settings: list[
            tuple[str, int | None, bool | None, str | None, float | None, bool | None]
        ] = []

    async def now(self, app: str) -> NowPlaying:
        """Records the read and returns the scripted track."""
        self.nows.append(app)
        return NowPlaying(
            app=app,
            state="playing",
            title="So What",
            artist="Miles Davis",
            album="Kind of Blue",
            position_s=65.0,
            duration_s=545.0,
        )

    async def act(self, app: str, action: str) -> NowPlaying:
        """Records the action and returns the scripted track."""
        self.actions.append((app, action))
        return await self.now(app)

    async def set(
        self,
        app: str,
        volume: int | None = None,
        shuffle: bool | None = None,
        repeat: str | bool | None = None,
        position_s: float | None = None,
        mute: bool | None = None,
    ) -> NowPlaying:
        """Records the settings and returns the scripted track."""
        self.settings.append((app, volume, shuffle, repeat, position_s, mute))
        return await self.now(app)


class FakeLibrary:
    """Stand-in for `MusicLibrary` that replays scripted values and records every call."""

    def __init__(
        self,
        tracks: list[dict] | None = None,
        playlists: list[dict] | None = None,
        devices: list[dict] | None = None,
        eq_state: str = "Equalizer on, preset Rock.",
        error: Exception | None = None,
    ):
        self._tracks = tracks or []
        self._playlists = playlists or []
        self._devices = devices or []
        self._eq_state = eq_state
        self._error = error
        self.calls: list[tuple] = []

    async def search(self, query: str, kind: str, n: int) -> list[dict]:
        """Records the search and returns the scripted tracks."""
        self.calls.append(("search", query, kind, n))
        return list(self._tracks)

    async def play_track(self, track_id: str):
        """Records the track played."""
        self.calls.append(("play_track", track_id))

    async def play_playlist(self, name: str, shuffle: bool | None = None):
        """Records the playlist played."""
        self.calls.append(("play_playlist", name, shuffle))

    async def play_album(self, album: str, artist: str = "", shuffle: bool | None = None) -> int:
        """Records the album played and answers its track count."""
        self.calls.append(("play_album", album, artist, shuffle))
        return 1

    async def playlists(self) -> list[dict]:
        """Records the listing and returns the scripted playlists."""
        self.calls.append(("playlists",))
        if self._error is not None:
            raise self._error
        return list(self._playlists)

    async def tracks(self, playlist: str, n: int) -> list[dict]:
        """Records the listing and returns the scripted tracks."""
        self.calls.append(("tracks", playlist, n))
        return list(self._tracks)

    async def create_playlist(self, name: str):
        """Records the created playlist."""
        self.calls.append(("create_playlist", name))

    async def rename_playlist(self, name: str, new_name: str):
        """Records the rename."""
        self.calls.append(("rename_playlist", name, new_name))

    async def add_to_playlist(self, playlist: str, track_ids: list[str]):
        """Records the added tracks."""
        self.calls.append(("add_to_playlist", playlist, track_ids))

    async def remove_from_playlist(self, playlist: str, track_id: str):
        """Records the removed track."""
        self.calls.append(("remove_from_playlist", playlist, track_id))

    async def delete_playlist(self, name: str):
        """Records the deleted playlist."""
        self.calls.append(("delete_playlist", name))

    async def rate(
        self,
        track_id: str | None = None,
        favorited: bool | None = None,
        disliked: bool | None = None,
        rating: int | None = None,
    ):
        """Records the marks."""
        self.calls.append(("rate", track_id, favorited, disliked, rating))

    async def airplay(self, select: list[str] | None = None) -> list[dict]:
        """Records the selection and returns the scripted devices."""
        self.calls.append(("airplay", select))
        return list(self._devices)

    async def eq(self, preset: str | None = None, enabled: bool | None = None) -> str:
        """Records the equalizer change and returns the scripted state line."""
        self.calls.append(("eq", preset, enabled))
        return self._eq_state


class FakeStage:
    """Stand-in for `ApprovalGate.stage` that holds the action and returns an id."""

    def __init__(self, action_id: str = "A-1"):
        self._action_id = action_id
        self.staged: list[tuple[str, Callable[[], Awaitable[str]]]] = []

    def __call__(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Holds the read-back and the action, and returns the scripted id."""
        self.staged.append((readback, run))
        return self._action_id


def music(
    player: FakePlayer | None = None,
    library: FakeLibrary | None = None,
    stage: FakeStage | None = None,
) -> MusicTools:
    """Builds `MusicTools` over the fakes."""
    return MusicTools(
        player or FakePlayer(), library or FakeLibrary(), stage or FakeStage(), "the owner"
    )


def handler(hands: MusicTools, name: str):
    """Returns the handler of the tool named `name`."""
    return next(item for item in hands.tools() if item.name == name).handler


def text_of(result: dict) -> str:
    """Returns the text of an MCP tool reply."""
    return result["content"][0]["text"]


def staged_line(action_id: str, readback: str) -> str:
    """Returns the staging line that carries `action_id` and `readback`."""
    return (
        f"Staged as {action_id}. The gate reads this back to the owner in its turn, one "
        f"staged action at a time: «{readback}». Finish the parts of the task that stand "
        f"without his answer, then end your turn and name the open action in `detail`. A "
        f"message follows with `{action_id} done: ...`, `{action_id} failed: ...`, "
        f"`{action_id} dropped: ...` or `{action_id} expired: ...`."
    )


async def test_now_playing_reads_music_and_answers_the_line():
    player = FakePlayer()
    result = await handler(music(player=player), "music_now_playing")({})
    assert text_of(result) == LINE
    assert player.nows == ["music"]


async def test_control_sends_the_action_and_answers_the_line():
    player = FakePlayer()
    result = await handler(music(player=player), "music_control")({"action": "next"})
    assert text_of(result) == LINE
    assert player.actions == [("music", "next")]


async def test_set_writes_every_setting_and_answers_the_line():
    player = FakePlayer()
    result = await handler(music(player=player), "music_set")(
        {"volume": 40, "shuffle": True, "repeat": "all", "position_s": 30.0}
    )
    assert text_of(result) == LINE
    assert player.settings == [("music", 40, True, "all", 30.0, None)]


async def test_search_lists_the_tracks_with_their_ids():
    library = FakeLibrary(tracks=[TRACK])
    result = await handler(music(library=library), "music_search")({"query": "miles", "n": 5})
    assert text_of(result) == "id:t1 So What by Miles Davis, from Kind of Blue, 9:05"
    assert library.calls == [("search", "miles", "songs", 5)]


async def test_play_with_a_track_id_plays_the_track():
    library = FakeLibrary()
    result = await handler(music(library=library), "music_play")({"track_id": "t1"})
    assert text_of(result) == LINE
    assert library.calls == [("play_track", "t1")]


async def test_playlists_lists_the_names_and_sizes():
    library = FakeLibrary(playlists=[RUNNING, MIX])
    result = await handler(music(library=library), "music_playlists")({})
    assert text_of(result) == "Running: 2 songs\nMix: 5 songs, smart"


async def test_playlist_tracks_lists_the_tracks_of_a_playlist():
    library = FakeLibrary(tracks=[TRACK])
    result = await handler(music(library=library), "music_playlist_tracks")(
        {"playlist": "Running", "n": 10}
    )
    assert text_of(result) == "id:t1 So What by Miles Davis, from Kind of Blue, 9:05"
    assert library.calls == [("tracks", "Running", 10)]


async def test_create_rename_and_add_report_their_result():
    library = FakeLibrary()
    hands = music(library=library)
    created = await handler(hands, "music_playlist_create")({"name": "Mix"})
    renamed = await handler(hands, "music_playlist_rename")({"name": "Mix", "new_name": "Drive"})
    added = await handler(hands, "music_playlist_add")(
        {"playlist": "Drive", "track_ids": ["t1", "t2"]}
    )
    assert text_of(created) == "Playlist Mix is ready."
    assert text_of(renamed) == "Renamed the playlist Mix to Drive."
    assert text_of(added) == "Added 2 tracks to the playlist Drive."
    assert library.calls == [
        ("create_playlist", "Mix"),
        ("rename_playlist", "Mix", "Drive"),
        ("add_to_playlist", "Drive", ["t1", "t2"]),
    ]


async def test_playlist_remove_stages_the_read_back_and_waits_for_the_yes():
    library = FakeLibrary(playlists=[RUNNING], tracks=[TRACK])
    stage = FakeStage()
    result = await handler(music(library=library, stage=stage), "music_playlist_remove")(
        {"playlist": "Running", "track_id": "t1"}
    )
    assert text_of(result) == staged_line(
        "A-1", "Remove «So What» by Miles Davis from the playlist Running."
    )
    readback, run = stage.staged[0]
    assert readback == "Remove «So What» by Miles Davis from the playlist Running."
    assert ("remove_from_playlist", "Running", "t1") not in library.calls
    assert await run() == "Removed «So What» by Miles Davis from the playlist Running."
    assert library.calls[-1] == ("remove_from_playlist", "Running", "t1")


async def test_playlist_delete_stages_the_count_and_waits_for_the_yes():
    library = FakeLibrary(playlists=[RUNNING])
    stage = FakeStage("A-7")
    result = await handler(music(library=library, stage=stage), "music_playlist_delete")(
        {"name": "Running"}
    )
    readback, run = stage.staged[0]
    assert text_of(result) == staged_line("A-7", readback)
    assert readback == "Delete the playlist Running with 2 songs."
    assert await run() == "Deleted the playlist Running."
    assert library.calls[-1] == ("delete_playlist", "Running")


async def test_rate_marks_the_current_track_or_the_one_named():
    library = FakeLibrary()
    hands = music(library=library)
    current = await handler(hands, "music_rate")({"favorited": True, "rating": 80})
    named = await handler(hands, "music_rate")({"track_id": "t1", "disliked": True})
    assert text_of(current) == "Marked the current track."
    assert text_of(named) == "Marked t1."
    assert library.calls == [
        ("rate", None, True, None, 80),
        ("rate", "t1", None, True, None),
    ]


async def test_airplay_lists_the_devices_and_selects_the_named_ones():
    library = FakeLibrary(
        devices=[
            {"name": "Kitchen", "selected": True, "available": True},
            {"name": "Study", "selected": False, "available": False},
        ]
    )
    result = await handler(music(library=library), "music_airplay")({"select": ["Kitchen"]})
    assert text_of(result) == "Kitchen: selected\nStudy: off, unavailable"
    assert library.calls == [("airplay", ["Kitchen"])]


async def test_eq_answers_the_library_state_line():
    library = FakeLibrary(eq_state="Equalizer on, preset Rock.")
    result = await handler(music(library=library), "music_eq")({"preset": "Rock", "enabled": True})
    assert text_of(result) == "Equalizer on, preset Rock."
    assert library.calls == [("eq", "Rock", True)]


async def test_a_library_error_comes_back_as_text():
    library = FakeLibrary(error=ValueError("No playlist is named Gone; the playlists are Running."))
    result = await handler(music(library=library), "music_playlists")({})
    assert text_of(result) == "No playlist is named Gone; the playlists are Running."
