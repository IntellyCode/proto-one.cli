# ruff: noqa: N802

import numpy as np

from jarvis.audio import avfaudio
from jarvis.audio.player_output_stream import PlayerOutputStream

RATE = 24000.0
BLOCKSIZE = 512


class FakePlayer:
    """A player node that records play, stop and each scheduled buffer with its handler."""

    def __init__(self):
        self.played = 0
        self.stopped = 0
        self.scheduled: list[tuple[object, object]] = []

    def play(self):
        """Records the play."""
        self.played += 1

    def stop(self):
        """Records the stop."""
        self.stopped += 1

    def scheduleBuffer_completionHandler_(self, buffer, handler):
        """Records the buffer and its completion handler."""
        self.scheduled.append((buffer, handler))


def format_24k():
    """Returns a 24 kHz mono `AVAudioFormat`."""
    return avfaudio.AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(RATE, 1)


def make_stream(
    player: FakePlayer, filled: list[np.ndarray], on_close=None
) -> PlayerOutputStream:
    """Returns a `PlayerOutputStream` whose callback records the data it fills."""

    def callback(outdata, frames, time_info, status):
        filled.append(outdata.copy())
        outdata.fill(0.25)

    return PlayerOutputStream(
        player, format_24k(), BLOCKSIZE, callback, on_close or (lambda: None)
    )


def test_start_plays_the_player_and_schedules_three_block_size_buffers():
    player = FakePlayer()
    filled: list[np.ndarray] = []
    make_stream(player, filled).start()
    assert player.played == 1
    assert len(player.scheduled) == 3
    assert all(buffer.frameLength() == BLOCKSIZE for buffer, _ in player.scheduled)
    assert len(filled) == 3
    assert all(indata.shape == (BLOCKSIZE, 1) for indata in filled)
    assert all(indata.dtype == np.float32 for indata in filled)


def test_a_completed_buffer_is_scheduled_again():
    player = FakePlayer()
    filled: list[np.ndarray] = []
    make_stream(player, filled).start()
    buffer, handler = player.scheduled[0]
    handler()
    assert len(player.scheduled) == 4
    assert player.scheduled[3][0] is buffer
    assert len(filled) == 4


def test_close_stops_the_player_and_reports_the_close_once():
    player = FakePlayer()
    closed: list[int] = []
    output = make_stream(player, [], lambda: closed.append(1))
    output.start()
    output.close()
    assert player.stopped == 1
    assert closed == [1]


def test_a_handler_that_fires_after_close_schedules_nothing():
    player = FakePlayer()
    output = make_stream(player, [])
    output.start()
    _, handler = player.scheduled[0]
    output.close()
    handler()
    assert len(player.scheduled) == 3


def test_rebind_plays_the_new_player_and_ignores_completions_of_the_old_one():
    old, new = FakePlayer(), FakePlayer()
    output = make_stream(old, [])
    output.start()
    _, stale = old.scheduled[0]
    output.rebind(new, format_24k())
    stale()
    assert (new.played, len(new.scheduled), len(old.scheduled)) == (1, 3, 3)
