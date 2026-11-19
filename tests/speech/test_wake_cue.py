import asyncio
from pathlib import Path

import numpy as np
import pytest

from jarvis.bus import EventBus
from jarvis.contracts import ListeningChanged
from jarvis.speech.audio_player import SAMPLE_RATE
from jarvis.speech.wake_cue import WakeCue
from tests.turns.fakes import settle

TINK = Path("/System/Library/Sounds/Tink.aiff")


async def run_cue(*reasons: tuple[bool, str], gain_db: float = -6) -> list[np.ndarray]:
    bus = EventBus(asyncio.get_running_loop())
    played: list[np.ndarray] = []
    cue = WakeCue(TINK, gain_db, bus, played.append)
    task = asyncio.create_task(cue.run())
    await settle()
    for muted, reason in reasons:
        bus.publish(ListeningChanged(ts=0.0, muted=muted, reason=reason))
    await settle()
    task.cancel()
    return played


async def test_the_file_decodes_to_the_players_rate_and_gain():
    full = WakeCue(TINK, 0, EventBus(asyncio.get_running_loop()), lambda samples: None).samples
    quiet = WakeCue(TINK, -6, EventBus(asyncio.get_running_loop()), lambda samples: None).samples
    assert full.dtype == np.float32
    assert len(full) == pytest.approx(0.56 * SAMPLE_RATE, abs=0.02 * SAMPLE_RATE)
    assert len(quiet) == len(full)
    assert np.abs(quiet).max() == pytest.approx(np.abs(full).max() * 10 ** (-6 / 20), rel=1e-3)


async def test_an_unmute_by_the_name_plays_the_cue_once():
    played = await run_cue((False, "name"))
    assert len(played) == 1
    assert len(played[0]) > 0


async def test_an_unmute_by_the_owner_plays_nothing():
    assert await run_cue((False, "owner")) == []


async def test_a_mute_plays_nothing():
    assert await run_cue((True, "idle"), (True, "name")) == []


async def test_a_failing_play_leaves_the_task_running():
    bus = EventBus(asyncio.get_running_loop())
    calls: list[int] = []

    def play(samples: np.ndarray):
        calls.append(1)
        raise RuntimeError("no stream")

    task = asyncio.create_task(WakeCue(TINK, -6, bus, play).run())
    await settle()
    for _ in range(2):
        bus.publish(ListeningChanged(ts=0.0, muted=False, reason="name"))
    await settle()
    assert len(calls) == 2
    assert not task.done()
    task.cancel()
