import subprocess
import sys
import time

import numpy as np
import pytest

from jarvis.helpers.sample_ring import SampleRing

WRITER = """
import sys
import numpy as np
from jarvis.helpers.sample_ring import SampleRing

ring = SampleRing.attach(sys.argv[1], int(sys.argv[2]), np.int64)
total = int(sys.argv[3])
sent = 0
while sent < total:
    sent += ring.write(np.arange(sent, min(sent + 97, total), dtype=np.int64))
ring.close()
"""


@pytest.fixture
def ring():
    made = SampleRing.create(100, np.int64)
    yield made
    made.unlink()
    made.close()


def test_items_keep_their_order_across_many_wraps(ring: SampleRing):
    out: list[int] = []
    for start in range(0, 1000, 37):
        assert ring.write(np.arange(start, start + 37, dtype=np.int64)) == 37
        out.extend(ring.read(37).tolist())
    assert out == list(range(1036))[: len(out)]
    assert ring.written == ring.consumed == len(out)


def test_write_returns_the_count_that_fits_when_the_ring_is_full(ring: SampleRing):
    assert ring.write(np.arange(80, dtype=np.int64)) == 80
    assert ring.write(np.arange(80, 160, dtype=np.int64)) == 20
    assert (ring.available(), ring.free()) == (100, 0)
    assert ring.read(5).tolist() == [0, 1, 2, 3, 4]
    assert ring.free() == 5


def test_read_into_fills_the_front_and_counts(ring: SampleRing):
    ring.write(np.arange(10, dtype=np.int64))
    out = np.full(16, -1, np.int64)
    assert ring.read_into(out) == 10
    assert out.tolist() == list(range(10)) + [-1] * 6


def test_a_second_process_writes_a_counting_sequence_that_arrives_once_and_in_order(
    ring: SampleRing,
):
    total = 300_000
    writer = subprocess.Popen(
        [sys.executable, "-c", WRITER, ring.name, "100", str(total)], stdout=subprocess.PIPE
    )
    received = np.empty(total, np.int64)
    count = 0
    deadline = time.monotonic() + 30
    while count < total and time.monotonic() < deadline:
        count += ring.read_into(received[count:])
    assert writer.wait(30) == 0
    assert count == total
    assert np.array_equal(received, np.arange(total))
