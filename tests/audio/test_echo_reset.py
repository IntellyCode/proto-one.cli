import threading

import numpy as np
import pytest

from jarvis.audio.echo_canceller import EchoCanceller
from jarvis.audio.echo_reset import GAP_S, EchoReset

RATE = 1000
GAP = round(GAP_S * RATE)
SPEECH = np.full(100, 0.1, np.float32)
SILENCE = np.zeros(100, np.float32)


class Built:
    """A build function that records the cancellers it made."""

    def __init__(self):
        self.made: list[EchoCanceller] = []

    def __call__(self) -> EchoCanceller:
        """Builds and records one canceller."""
        self.made.append(EchoCanceller(False, True))
        return self.made[-1]


@pytest.fixture
def parts():
    built = Built()
    swaps: list[int] = []
    return EchoReset(built, RATE, lambda: swaps.append(1)), built, swaps


def silence(reset: EchoReset, samples: int) -> None:
    for _ in range(samples // len(SILENCE)):
        reset.canceller(SILENCE)


def test_a_reply_start_with_the_mark_swaps_once_and_calls_on_swap(parts):
    reset, built, swaps = parts
    first = reset.canceller(SPEECH)
    reset.mark()
    silence(reset, GAP)
    second = reset.canceller(SPEECH)
    assert second is built.made[1] and second is not first
    assert swaps == [1]
    assert reset.canceller(SPEECH) is second
    assert swaps == [1]


def test_a_reply_start_without_the_mark_keeps_the_canceller(parts):
    reset, built, swaps = parts
    first = reset.canceller(SPEECH)
    silence(reset, GAP)
    assert reset.canceller(SPEECH) is first
    assert swaps == []


def test_a_mark_set_mid_reply_waits_for_the_next_reply(parts):
    reset, built, swaps = parts
    first = reset.canceller(SPEECH)
    reset.mark()
    assert reset.canceller(SPEECH) is first
    assert swaps == []
    silence(reset, GAP)
    assert reset.canceller(SPEECH) is not first
    assert swaps == [1]


def test_zero_runs_shorter_than_the_gap_keep_the_reply_open(parts):
    reset, built, swaps = parts
    first = reset.canceller(SPEECH)
    reset.mark()
    silence(reset, GAP - len(SILENCE))
    assert reset.canceller(SPEECH) is first
    assert swaps == []


def test_trailing_zeros_of_a_block_count_toward_the_gap(parts):
    reset, built, swaps = parts
    reset.canceller(SPEECH)
    reset.mark()
    reset.canceller(np.concatenate((SPEECH[:10], np.zeros(90, np.float32))))
    silence(reset, GAP - 90 - 10)
    reset.canceller(np.zeros(10, np.float32))
    reset.canceller(SPEECH)
    assert swaps == [1]


def test_the_builder_refills_the_spare_after_a_swap(parts):
    reset, built, swaps = parts
    reset.canceller(SPEECH)
    reset.mark()
    silence(reset, GAP)
    reset.canceller(SPEECH)
    assert reset.wait_spare(5.0)
    assert len(built.made) == 3
    reset.mark()
    silence(reset, GAP)
    assert reset.canceller(SPEECH) is built.made[2]


def test_a_reply_start_without_a_ready_spare_keeps_the_mark():
    release = threading.Event()
    count = [0]

    def build() -> EchoCanceller:
        count[0] += 1
        if count[0] > 2:
            release.wait(5.0)
        return EchoCanceller(False, True)

    swaps: list[int] = []
    reset = EchoReset(build, RATE, lambda: swaps.append(1))
    reset.canceller(SPEECH)
    reset.mark()
    silence(reset, GAP)
    reset.canceller(SPEECH)
    reset.mark()
    silence(reset, GAP)
    live = reset.canceller(SPEECH)
    assert swaps == [1]
    release.set()
    assert reset.wait_spare(5.0)
    silence(reset, GAP)
    assert reset.canceller(SPEECH) is not live
    assert swaps == [1, 1]
