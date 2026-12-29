from jarvis.mac.now_playing import NowPlaying
from jarvis.mac.spotify.spotify_tools import SpotifyTools
from tests.fakes.served import served

LINE = "So What by Miles Davis, from Kind of Blue: playing, 1:05 of 9:05."


class FakePlayer:
    """Stand-in for `PlayerRemote` that records every call and reports a playing track."""

    def __init__(self):
        self.nows = 0
        self.actions: list[str] = []
        self.settings: list[dict] = []

    async def now(self) -> NowPlaying:
        """Counts the read and returns the scripted track."""
        self.nows += 1
        return NowPlaying(
            app="spotify",
            state="playing",
            title="So What",
            artist="Miles Davis",
            album="Kind of Blue",
            position_s=65.0,
            duration_s=545.0,
        )

    async def act(self, action: str) -> NowPlaying:
        """Records the action and returns the scripted track."""
        self.actions.append(action)
        return await self.now()

    async def set(self, **settings) -> NowPlaying:
        """Records the settings and returns the scripted track."""
        self.settings.append(settings)
        return await self.now()


class FakeRemote:
    """Stand-in for `SpotifyRemote` that records every played URI."""

    def __init__(self, error: Exception | None = None):
        self._error = error
        self.calls: list[tuple[str, str]] = []

    async def play(self, uri: str, context: str = ""):
        """Records the play, raising the scripted error."""
        self.calls.append((uri, context))
        if self._error is not None:
            raise self._error


def spotify(player: FakePlayer | None = None, remote: FakeRemote | None = None) -> SpotifyTools:
    """Builds `SpotifyTools` over the fakes."""
    return SpotifyTools(player or FakePlayer(), remote or FakeRemote())


def handler(hands: SpotifyTools, name: str):
    """Returns the handler of the tool named `name`."""
    return next(item for item in served(hands.tools()) if item.name == name).handler


def text_of(result: dict) -> str:
    """Returns the text of an MCP tool reply."""
    return result["content"][0]["text"]


async def test_the_tool_list_is_the_spotify_set():
    assert [item.name for item in spotify().tools()] == [
        "spotify_now_playing",
        "spotify_control",
        "spotify_set",
        "spotify_play",
    ]


async def test_now_playing_reads_spotify_and_answers_the_line():
    player = FakePlayer()
    result = await handler(spotify(player=player), "spotify_now_playing")({})
    assert text_of(result) == LINE
    assert player.nows == 1


async def test_now_playing_adds_the_uri_and_details_line():
    class Detailed(FakePlayer):
        async def now(self) -> NowPlaying:
            """Returns a track with its URI and album artist."""
            record = await super().now()
            return record.model_copy(
                update={"url": "spotify:track:abc", "album_artist": "Miles Davis"}
            )

    result = await handler(spotify(player=Detailed()), "spotify_now_playing")({})
    assert text_of(result) == f"{LINE}\nURI spotify:track:abc; album artist Miles Davis"


async def test_control_takes_playpause():
    player = FakePlayer()
    await handler(spotify(player=player), "spotify_control")({"action": "playpause"})
    assert player.actions == ["playpause"]


async def test_control_sends_the_action_and_answers_the_line():
    player = FakePlayer()
    result = await handler(spotify(player=player), "spotify_control")({"action": "pause"})
    assert text_of(result) == LINE
    assert player.actions == ["pause"]


async def test_set_writes_every_setting_and_answers_the_line():
    player = FakePlayer()
    result = await handler(spotify(player=player), "spotify_set")(
        {"volume": 25, "shuffle": False, "repeat": True, "position_s": 12.0}
    )
    assert text_of(result) == LINE
    assert player.settings == [{"volume": 25, "shuffle": False, "repeat": True, "position_s": 12.0}]


async def test_play_plays_the_uri_in_its_context_and_answers_the_line():
    player, remote = FakePlayer(), FakeRemote()
    result = await handler(spotify(player=player, remote=remote), "spotify_play")(
        {"uri": "spotify:track:abc", "context": "spotify:album:xyz"}
    )
    assert text_of(result) == LINE
    assert remote.calls == [("spotify:track:abc", "spotify:album:xyz")]
    assert player.nows == 1


async def test_a_refused_uri_comes_back_as_text():
    remote = FakeRemote(error=ValueError("A Spotify URI starts with spotify:."))
    result = await handler(spotify(remote=remote), "spotify_play")({"uri": "https://x"})
    assert text_of(result) == "A Spotify URI starts with spotify:."
