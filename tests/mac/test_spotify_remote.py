import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.mac.spotify_remote import (
    BUNDLE,
    PLAY_IN_CONTEXT,
    PLAY_TRACK,
    URI_HINT,
    SpotifyRemote,
)


class FakeRunner:
    """Stand-in for `OsaRunner` that records AppleScript calls and replays scripted errors."""

    def __init__(self, errors: dict[str, Exception] | None = None):
        self._errors = errors or {}
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def applescript(self, script: str, *args: str) -> str:
        """Records the call and raises the error scripted for that script."""
        self.calls.append((script, args))
        if script in self._errors:
            raise self._errors[script]
        return ""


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
        self.reads = 0
        self.restores: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        """Counts the read and returns the scripted frontmost process."""
        self.reads += 1
        return self._front

    async def restore(self, before: tuple[int, str] | None, app_bundle: str) -> bool:
        """Records the restore and returns whether it happened."""
        self.restores.append((before, app_bundle))
        return True


def remote(
    runner: FakeRunner,
    launcher: FakeLauncher | None = None,
    keeper: FakeKeeper | None = None,
) -> SpotifyRemote:
    """Builds a `SpotifyRemote` over the fakes."""
    return SpotifyRemote(runner, launcher or FakeLauncher(), keeper or FakeKeeper())


async def test_a_track_uri_plays_without_a_context():
    runner = FakeRunner()
    await remote(runner).play("spotify:track:4uLU6hMCjMI75M1A2tKUQC")
    assert runner.calls == [(PLAY_TRACK, ("spotify:track:4uLU6hMCjMI75M1A2tKUQC",))]


async def test_a_context_uri_plays_the_track_inside_it():
    runner = FakeRunner()
    await remote(runner).play(
        "spotify:track:4uLU6hMCjMI75M1A2tKUQC", "spotify:album:1DFixLWuPkv3KT3TnV35m3"
    )
    assert runner.calls == [
        (
            PLAY_IN_CONTEXT,
            ("spotify:track:4uLU6hMCjMI75M1A2tKUQC", "spotify:album:1DFixLWuPkv3KT3TnV35m3"),
        )
    ]


async def test_a_closed_spotify_starts_hidden_and_gives_the_front_back():
    runner = FakeRunner()
    launcher = FakeLauncher()
    keeper = FakeKeeper((501, "com.apple.Terminal"))
    await remote(runner, launcher, keeper).play("spotify:track:abc")
    assert launcher.ensured == [BUNDLE]
    assert keeper.reads == 1
    assert keeper.restores == [((501, "com.apple.Terminal"), BUNDLE)]


async def test_a_uri_without_the_prefix_answers_the_form_to_use():
    runner = FakeRunner()
    launcher = FakeLauncher()
    with pytest.raises(ValueError) as error:
        await remote(runner, launcher).play("https://open.spotify.com/track/abc")
    assert str(error.value) == URI_HINT
    assert runner.calls == []
    assert launcher.ensured == []


async def test_automation_off_answers_the_grant_line():
    runner = FakeRunner(errors={PLAY_TRACK: OsaError("Not authorized (-1743)")})
    with pytest.raises(AccessError, match="Privacy & Security, Automation"):
        await remote(runner).play("spotify:track:abc")
