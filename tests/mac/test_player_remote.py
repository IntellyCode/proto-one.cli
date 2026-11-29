import re

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.player_remote import (
    ACT,
    BUNDLES,
    MUSIC_ACT,
    SETTINGS_MUSIC,
    STATE_MUSIC,
    STATE_SPOTIFY,
    PlayerRemote,
)

ACTIONS = {ACT.format(bundle=bundle) for bundle in BUNDLES.values()} | {MUSIC_ACT}


class FakeRunner:
    """Stand-in for `OsaRunner` that records AppleScript and JXA calls and replays state answers."""

    def __init__(
        self,
        answers: list[str] | None = None,
        errors: dict[str, Exception] | None = None,
    ):
        self._answers = list(answers or [])
        self._errors = errors or {}
        self.reads = 0
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.jxa_calls: list[tuple[str, tuple[str, ...]]] = []

    async def applescript(self, script: str, *args: str) -> str:
        """Records the call and returns the next state answer, repeating the last one."""
        self.calls.append((script, args))
        if script in self._errors:
            raise self._errors[script]
        if script in ACTIONS:
            return ""
        value = self._answers[min(self.reads, len(self._answers) - 1)]
        self.reads += 1
        return value

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Records the settings call and reports it done."""
        self.jxa_calls.append((script, args))
        if script in self._errors:
            raise self._errors[script]
        return "ok"


class FakeLauncher:
    """Stand-in for `AppLauncher` that replays running answers and records hidden launches."""

    def __init__(self, running: list[bool], starts: bool = True):
        self._running = running
        self._starts = starts
        self.reads = 0
        self.launched: list[str] = []

    async def running(self, bundle_id: str) -> bool:
        """Returns the next scripted answer, repeating the last one."""
        value = self._running[min(self.reads, len(self._running) - 1)]
        self.reads += 1
        return value

    async def ensure(self, bundle_id: str) -> bool:
        """Records the hidden launch and returns whether the app starts."""
        self.launched.append(bundle_id)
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


class FakeClock:
    """A clock that moves one second forward on every call."""

    def __init__(self):
        self._now = 0.0

    def __call__(self) -> float:
        """Returns the current time and moves one second forward."""
        value = self._now
        self._now += 1.0
        return value


def player(
    runner: FakeRunner,
    launcher: FakeLauncher,
    keeper: FakeKeeper | None = None,
    clock: FakeClock | None = None,
    deadline_s: float = 3.0,
) -> PlayerRemote:
    """Builds a `PlayerRemote` over the fakes with a zero poll interval."""
    return PlayerRemote(
        runner, launcher, keeper or FakeKeeper(), 0.0, deadline_s, clock or FakeClock()
    )


async def test_now_on_a_closed_app_reports_stopped_without_a_launch():
    runner = FakeRunner()
    launcher = FakeLauncher([False])
    playing = await player(runner, launcher).now("spotify")
    assert playing.state == "stopped"
    assert launcher.launched == []
    assert runner.calls == []


async def test_play_on_a_closed_app_launches_it_hidden():
    runner = FakeRunner(["playing\t\t\t\t0\t0"])
    launcher = FakeLauncher([False, True])
    playing = await player(runner, launcher).act("spotify", "play")
    assert playing.state == "playing"
    assert launcher.launched == [BUNDLES["spotify"]]
    assert (ACT.format(bundle=BUNDLES["spotify"]), ("play",)) in runner.calls


async def test_a_player_slow_to_start_answers_with_the_starting_line():
    runner = FakeRunner()
    launcher = FakeLauncher([False], starts=False)
    with pytest.raises(AccessError) as error:
        await player(runner, launcher).act("spotify", "play")
    assert str(error.value) == (
        "Spotify is still starting; the request can run again in a moment."
    )


async def test_spotify_duration_is_read_in_milliseconds():
    runner = FakeRunner(["playing\tAurora\tMaya\tNight\t12.5\t240000"])
    launcher = FakeLauncher([True])
    playing = await player(runner, launcher).now("spotify")
    assert playing.position_s == 12.5
    assert playing.duration_s == 240.0
    assert runner.calls == [(STATE_SPOTIFY, ())]


DICTIONARY_TERMS = {
    "artwork",
    "starred",
    "name",
    "artist",
    "album",
    "duration",
    "popularity",
    "id",
    "repeating",
    "shuffling",
    "track",
    "position",
}


@pytest.mark.parametrize("script", [STATE_SPOTIFY, STATE_MUSIC])
def test_state_scripts_assign_no_dictionary_term(script):
    assigned = set(re.findall(r"^\s*set (\w+) to", script, flags=re.MULTILINE))
    assert assigned
    assert not assigned & DICTIONARY_TERMS


async def test_the_action_word_goes_as_argv():
    runner = FakeRunner(["playing\t\t\t\t0\t0"])
    launcher = FakeLauncher([True])
    await player(runner, launcher).act("music", "next")
    assert (ACT.format(bundle=BUNDLES["music"]), ("next",)) in runner.calls


async def test_stop_runs_the_music_script_and_waits_for_stopped():
    runner = FakeRunner(["playing\tAurora\tMaya\tNight\t12.5\t185", "stopped"])
    launcher = FakeLauncher([True])
    record = await player(runner, launcher).act("music", "stop")
    assert record.state == "stopped"
    assert (MUSIC_ACT, ("stop",)) in runner.calls


async def test_a_music_only_action_on_spotify_raises():
    runner = FakeRunner()
    with pytest.raises(ValueError) as error:
        await player(runner, FakeLauncher([True])).act("spotify", "stop")
    assert str(error.value) == "Spotify takes play, pause, playpause, next and previous."
    assert runner.calls == []


async def test_a_player_that_never_shows_the_act_returns_at_the_deadline():
    runner = FakeRunner(["stopped"])
    launcher = FakeLauncher([True])
    record = await player(runner, launcher, deadline_s=3.0).act("spotify", "play")
    assert record.state == "stopped"
    assert runner.reads <= 5


async def test_the_front_goes_back_after_play():
    runner = FakeRunner(
        ["paused\tAurora\tMaya\tNight\t1\t240000", "playing\tAurora\tMaya\tNight\t1.5\t240000"]
    )
    launcher = FakeLauncher([False, True])
    keeper = FakeKeeper((501, "com.apple.Terminal"))
    record = await player(runner, launcher, keeper).act("spotify", "play")
    assert record.state == "playing"
    assert keeper.fronts == [(501, "com.apple.Terminal")]
    assert keeper.restores == [((501, "com.apple.Terminal"), "com.spotify.client")]


async def test_set_music_writes_the_fields_as_one_json_argv():
    runner = FakeRunner(["playing\tAurora\tMaya\tNight\t12.5\t185"])
    launcher = FakeLauncher([True])
    record = await player(runner, launcher).set(
        "music", volume=40, shuffle=True, repeat="all", position_s=12.5
    )
    assert runner.jxa_calls == [
        (
            SETTINGS_MUSIC,
            (
                '{"volume": 40, "shuffle": true, "repeat": "all", "position": 12.5, '
                '"mute": null}',
            ),
        )
    ]
    assert record.state == "playing"


async def test_playpause_waits_for_the_state_to_change():
    runner = FakeRunner(
        ["playing\tAurora\tMaya\tNight\t1\t240000", "paused\tAurora\tMaya\tNight\t1\t240000"]
    )
    record = await player(runner, FakeLauncher([True])).act("spotify", "playpause")
    assert record.state == "paused"
    assert (ACT.format(bundle=BUNDLES["spotify"]), ("playpause",)) in runner.calls


async def test_spotify_details_fill_the_record():
    reply = "\t".join(
        ["playing", "Aurora", "Maya", "Night", "12.5", "240000", "spotify:track:abc", "true"]
        + ["Maya B", "3", "1", "42", "https://img/x", "true", ""]
    )
    record = await player(FakeRunner([reply]), FakeLauncher([True])).now("spotify")
    assert (record.url, record.album_artist, record.track_number) == (
        "spotify:track:abc",
        "Maya B",
        3,
    )
    assert (record.disc_number, record.played_count, record.artwork_url) == (1, 42, "https://img/x")
    assert (record.starred, record.repeating_enabled, record.shuffling_enabled) == (
        True,
        True,
        None,
    )


async def test_missing_value_fields_read_as_unknown():
    reply = "\t".join(
        ["playing", "Episode", "Host", "Show", "1", "60000", "spotify:episode:abc"]
        + ["missing value"] * 7
    )
    record = await player(FakeRunner([reply]), FakeLauncher([True])).now("spotify")
    assert (record.track_number, record.disc_number, record.played_count) == (0, 0, 0)
    assert (record.album_artist, record.artwork_url) == ("", "")
    assert (record.starred, record.repeating_enabled, record.shuffling_enabled) == (
        None,
        None,
        None,
    )
