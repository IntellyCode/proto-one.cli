from jarvis.mac.now_playing import NowPlaying, clock, playing_line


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
