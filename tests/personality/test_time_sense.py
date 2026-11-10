from datetime import datetime

import pytest

from jarvis.contracts import ConversationRecord, HeartbeatRecord
from jarvis.personality.time_sense import TimeSense
from tests.contracts.samples import CONVERSATION_RECORD, HEARTBEAT_RECORD
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.personality.samples import BERLIN, NOW


def at(hour: int, minute: int, day: int = 6) -> float:
    return datetime(2026, 11, day, hour, minute, tzinfo=BERLIN).timestamp()


def finding(tick_id: str, ts: float, **fields) -> HeartbeatRecord:
    return HEARTBEAT_RECORD.model_copy(update={"tick_id": tick_id, "ts": ts, **fields})


def current(started_ts: float) -> ConversationRecord:
    return CONVERSATION_RECORD.model_copy(
        update={"conversation_id": "C-2", "started_ts": started_ts}
    )


@pytest.mark.parametrize(
    ("seconds", "words"),
    [
        (0, "0 s"),
        (42.4, "42 s"),
        (200, "3 min 20 s"),
        (14 * 60, "14 min"),
        (20 * 3600 + 32 * 60 + 10, "20 h 32 min"),
        (3 * 3600, "3 h"),
        (2 * 86_400 + 4 * 3600 + 59, "2 d 4 h"),
    ],
)
def test_duration_shows_the_two_largest_units(time_sense: TimeSense, seconds, words):
    assert time_sense.duration(seconds) == words


@pytest.mark.parametrize(
    ("ts", "words"),
    [
        (at(18, 2), "today 18:02 (1 h 10 min ago)"),
        (at(22, 40, day=5), "yesterday 22:40 (20 h 32 min ago)"),
        (at(9, 12, day=3), "Tue 09:12 (3 d 10 h ago)"),
        (
            datetime(2026, 10, 20, 10, 0, tzinfo=BERLIN).timestamp(),
            "2026-10-20 10:00 (17 d 10 h ago)",
        ),
    ],
)
def test_moment_names_the_day_relative_to_now(time_sense: TimeSense, ts, words):
    assert time_sense.moment(ts, NOW) == words


@pytest.mark.parametrize(
    ("hour", "band"),
    [(3, "night"), (6, "early_morning"), (11, "morning"), (15, "afternoon"), (20, "evening")]
    + [(22, "late_evening"), (0, "night")],
)
def test_band_follows_the_local_hour(time_sense: TimeSense, hour, band):
    assert time_sense.band(at(hour, 30)) == band


def test_parse_reads_naive_times_in_the_configured_zone(time_sense: TimeSense):
    assert time_sense.parse("2026-11-06T19:12") == NOW
    assert time_sense.parse("2026-11-06T18:12+00:00") == NOW


async def test_block_renders_the_clock_in_words(time_sense, turns, conversations, heartbeats):
    await conversations.open("C-1", at(21, 0, day=5))
    await conversations.close("C-1", at(22, 40, day=5), 4)
    await conversations.open("C-2", NOW - 14 * 60)
    await turns.append(turn("T-1", "C-2", NOW - 201, "Are you there?", speaker="user"))
    await heartbeats.append(finding("H-1", at(20, 0, day=5)))
    await heartbeats.append(finding("H-2", at(17, 40)))
    await heartbeats.append(finding("H-3", at(18, 0), outcome="quiet"))
    block = await time_sense.block(NOW, current(NOW - 14 * 60))
    assert block == (
        "Now: Fri 2026-11-06 19:12 CET, evening.\n"
        "This conversation started 14 min ago.\n"
        "Last message from Denis: 3 min 20 s ago.\n"
        "Previous conversation ended yesterday 22:40 (20 h 32 min ago).\n"
        "Heartbeat findings since then: 1, the latest today 17:40 (1 h 32 min ago)."
    )


async def test_block_names_the_owner_by_the_current_name(turns, conversations, heartbeats):
    named = owner(None)
    time_sense = TimeSense(turns, conversations, heartbeats, "Europe/Berlin", named)
    await conversations.open("C-1", NOW - 60)
    await turns.append(turn("T-1", "C-1", NOW - 42, "Hello.", speaker="user"))
    block = await time_sense.block(NOW, None)
    assert block.endswith("\nLast message from the owner: 41 s ago.")
    named.name = "Theo"
    block = await time_sense.block(NOW, None)
    assert block.endswith("\nLast message from Theo: 41 s ago.")


async def test_block_without_history_shows_the_clock_only(time_sense):
    assert await time_sense.block(at(23, 5), None) == "Now: Fri 2026-11-06 23:05 CET, late evening."
