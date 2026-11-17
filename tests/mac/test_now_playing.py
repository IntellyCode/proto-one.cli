from jarvis.mac.now_playing import NowPlaying, clock, detail_line, playing_line


def test_now_playing_holds_the_player_fields():
    playing = NowPlaying(
        app="spotify",
        state="playing",
        title="Aurora",
        artist="Maya",
        album="Night",
        url="spotify:track:4uLU6hMCjMI75M1A2tKUQC",
        position_s=12.5,
        duration_s=240.0,
    )
    assert playing.state == "playing"
    assert playing.artist == "Maya"
    assert playing.duration_s == 240.0
    assert playing.url == "spotify:track:4uLU6hMCjMI75M1A2tKUQC"


def test_a_playing_track_reads_as_one_line():
    record = NowPlaying(
        app="music",
        state="playing",
        title="Nocturne",
        artist="Alex",
        album="Dusk",
        position_s=65.0,
        duration_s=185.0,
    )
    assert playing_line(record) == (
        "Nocturne by Alex, from Dusk: playing, 1:05 of 3:05."
    )


def test_clock_reads_minutes_and_a_two_digit_count_of_seconds():
    assert clock(0.0) == "0:00"
    assert clock(9.6) == "0:10"
    assert clock(185.0) == "3:05"


def test_detail_line_names_the_uri_and_the_details():
    record = NowPlaying(
        app="spotify",
        state="playing",
        url="spotify:track:abc",
        album_artist="Maya B",
        track_number=3,
        disc_number=1,
        played_count=42,
        starred=False,
        shuffling_enabled=True,
        artwork_url="https://img/x",
    )
    assert detail_line(record) == (
        "URI spotify:track:abc; album artist Maya B; track 3, disc 1; played 42 times; "
        "unstarred; shuffling available; artwork https://img/x"
    )
    assert detail_line(NowPlaying(app="spotify", state="stopped")) == ""
