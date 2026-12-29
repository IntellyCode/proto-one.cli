from jarvis.machine.macos.badge_feed import BadgeFeed


def feed() -> tuple[BadgeFeed, list[float]]:
    clock = [5.0]
    return BadgeFeed(now=lambda: clock[0]), clock


def test_the_feed_starts_hidden():
    made, _ = feed()
    assert made.snapshot().state == "hidden"


def test_a_state_line_sets_the_state_and_its_start_time():
    made, clock = feed()
    clock[0] = 7.0
    made.read('{"state": "finishing"}')
    snapshot = made.snapshot()
    assert (snapshot.state, snapshot.since) == ("finishing", 7.0)


def test_levels_clamp_and_a_new_recording_resets_them():
    made, _ = feed()
    made.read('{"level": 1.7}')
    assert made.snapshot().level == 1.0
    made.read('{"state": "recording"}')
    assert made.snapshot().level == 0.0


def test_other_lines_change_nothing():
    made, _ = feed()
    for line in ("not json", "[1, 2]", '{"state": "blinking"}', '{"level": "loud"}'):
        made.read(line)
    snapshot = made.snapshot()
    assert (snapshot.state, snapshot.level) == ("hidden", 0.0)
