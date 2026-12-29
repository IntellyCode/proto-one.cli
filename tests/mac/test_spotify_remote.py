import pytest

from jarvis.mac.spotify.spotify_remote import (
    PLAY_IN_CONTEXT,
    PLAY_TRACK,
    URI_HINT,
    SpotifyRemote,
)
from tests.mac.script_fake import ScriptedMac, scripted


def remote() -> tuple[SpotifyRemote, ScriptedMac]:
    """Returns the adapter over a Mac that runs every script."""
    app, mac = scripted("Spotify", "com.spotify.client")
    mac.rule("on run argv", "")
    return SpotifyRemote(app), mac


async def test_a_track_uri_plays_without_a_context():
    spotify, mac = remote()
    await spotify.play("spotify:track:4uLU6hMCjMI75M1A2tKUQC")
    assert mac.scripts == [(PLAY_TRACK, ("spotify:track:4uLU6hMCjMI75M1A2tKUQC",))]


async def test_a_context_uri_plays_the_track_inside_it():
    spotify, mac = remote()
    await spotify.play("spotify:track:abc", "spotify:album:xyz")
    assert mac.scripts == [(PLAY_IN_CONTEXT, ("spotify:track:abc", "spotify:album:xyz"))]


async def test_a_uri_without_the_prefix_answers_the_form_to_use():
    spotify, mac = remote()
    with pytest.raises(ValueError) as error:
        await spotify.play("https://open.spotify.com/track/abc")
    assert str(error.value) == URI_HINT
    assert mac.calls == []
