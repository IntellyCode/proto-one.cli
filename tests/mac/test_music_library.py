import json
from pathlib import Path

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.music_library import (
    ADD_TO_PLAYLIST,
    AIRPLAY_LIST,
    AIRPLAY_SELECT,
    BUNDLE,
    EQ,
    PLAY_ALBUM,
    PLAY_PLAYLIST,
    PLAY_TRACK,
    PLAYLISTS,
    SEARCH,
    TRACKS,
    MusicLibrary,
)
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that records JXA calls and replays scripted answers."""

    def __init__(
        self,
        answers: dict[str, str] | None = None,
        errors: dict[str, Exception] | None = None,
    ):
        self._answers = answers or {}
        self._errors = errors or {}
        self.calls: list[tuple[str, tuple[str, ...], float | None]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Records the call and returns the answer scripted for that script."""
        self.calls.append((script, args, timeout_s))
        if script in self._errors:
            raise self._errors[script]
        return self._answers.get(script, "ok")


class FakeLauncher:
    """Stand-in for `AppLauncher` that records the hidden starts and their outcome."""

    def __init__(self, starts: bool = True):
        self._starts = starts
        self.ensured: list[str] = []

    async def ensure(self, bundle_id: str) -> bool:
        """Records the hidden start and returns whether the app starts."""
        self.ensured.append(bundle_id)
        return self._starts


class FakeKeeper:
    """Stand-in for `FocusKeeper` that records the front reads and the restores."""

    def __init__(self, front: tuple[int, str] | None = (501, "com.apple.Terminal")):
        self._front = front
        self.fronts: list[tuple[int, str] | None] = []
        self.restores: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        """Records the read and returns the scripted frontmost process."""
        self.fronts.append(self._front)
        return self._front

    async def restore(self, before: tuple[int, str] | None, app_bundle: str) -> bool:
        """Records the restore and returns whether it happened."""
        self.restores.append((before, app_bundle))
        return True


def library(
    runner: FakeRunner,
    queue_file: Path,
    launcher: FakeLauncher | None = None,
    keeper: FakeKeeper | None = None,
) -> MusicLibrary:
    """Builds a `MusicLibrary` over the fakes with a sixty-second call limit."""
    return MusicLibrary(
        runner,
        launcher or FakeLauncher(),
        keeper or FakeKeeper(),
        60.0,
        "Jarvis queue",
        queue_file,
    )


async def test_search_asks_for_track_names_and_parses_the_json(tmp_path):
    found = [{"id": "ABC", "name": "Aurora", "artist": "Maya", "album": "Night", "duration": 240.0}]
    runner = FakeRunner({SEARCH: json.dumps(found)})
    tracks = await library(runner, tmp_path / "queue.json").search("aurora", "songs", 5)
    assert tracks == found
    assert runner.calls == [(SEARCH, ("aurora", "names", "5"), 60.0)]


async def test_a_call_starts_music_hidden_and_gives_the_front_back(tmp_path):
    runner = FakeRunner()
    launcher = FakeLauncher()
    keeper = FakeKeeper((501, "com.apple.Terminal"))
    await library(runner, tmp_path / "queue.json", launcher, keeper).play_track("ABC")
    assert launcher.ensured == [BUNDLE]
    assert runner.calls == [(PLAY_TRACK, ("ABC",), 60.0)]
    assert keeper.fronts == [(501, "com.apple.Terminal")]
    assert keeper.restores == [((501, "com.apple.Terminal"), BUNDLE)]


async def test_play_playlist_sends_the_shuffle_flag(tmp_path):
    runner = FakeRunner()
    await library(runner, tmp_path / "queue.json").play_playlist("Running", shuffle=True)
    assert runner.calls == [(PLAY_PLAYLIST, ("Running", "true"), 60.0)]


async def test_play_album_passes_the_queue_name_and_id(tmp_path):
    queue_file = tmp_path / "queue.json"
    queue_file.write_text(json.dumps({"persistent_id": "PID-1"}))
    runner = FakeRunner({PLAY_ALBUM: json.dumps({"count": 12, "id": "PID-1"})})
    count = await library(runner, queue_file).play_album("Blue", "Joni Mitchell", shuffle=True)
    assert count == 12
    assert runner.calls == [
        (PLAY_ALBUM, ("Blue", "Joni Mitchell", "Jarvis queue", "true", "PID-1"), 60.0)
    ]


async def test_playlists_parse_the_names_counts_and_smart_flag(tmp_path):
    found = [{"name": "Running", "count": 12, "smart": False}]
    runner = FakeRunner({PLAYLISTS: json.dumps(found)})
    assert await library(runner, tmp_path / "queue.json").playlists() == found


async def test_tracks_asks_for_the_playlist_and_the_count(tmp_path):
    found = [{"id": "ABC", "name": "Aurora", "artist": "Maya", "album": "Night", "duration": 240.0}]
    runner = FakeRunner({TRACKS: json.dumps(found)})
    assert await library(runner, tmp_path / "queue.json").tracks("Running", 20) == found
    assert runner.calls == [(TRACKS, ("Running", "20"), 60.0)]


async def test_add_to_playlist_sends_the_ids_as_one_json_argv(tmp_path):
    runner = FakeRunner()
    await library(runner, tmp_path / "queue.json").add_to_playlist("Running", ["ABC", "DEF"])
    assert runner.calls == [(ADD_TO_PLAYLIST, ("Running", '["ABC", "DEF"]'), 60.0)]


async def test_airplay_with_a_selection_asks_for_the_devices_after(tmp_path):
    devices = [{"name": "Kitchen", "selected": True, "available": True}]
    runner = FakeRunner({AIRPLAY_LIST: json.dumps(devices)})
    found = await library(runner, tmp_path / "queue.json").airplay(["Kitchen"])
    assert found == devices
    assert runner.calls == [
        (AIRPLAY_SELECT, ('["Kitchen"]',), 60.0),
        (AIRPLAY_LIST, (), 60.0),
    ]


async def test_eq_reports_the_preset_and_switch(tmp_path):
    runner = FakeRunner({EQ: json.dumps({"preset": "Bass Booster", "enabled": True})})
    line = await library(runner, tmp_path / "queue.json").eq("Bass Booster", enabled=True)
    assert line == "Equalizer on, preset Bass Booster."
    assert runner.calls == [(EQ, ("Bass Booster", "true"), 60.0)]


async def test_automation_off_answers_the_grant_line(tmp_path):
    runner = FakeRunner(errors={PLAY_TRACK: OsaError("Not authorized (-1743)")})
    with pytest.raises(AccessError, match="Privacy & Security, Automation"):
        await library(runner, tmp_path / "queue.json").play_track("ABC")
