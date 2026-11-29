import asyncio
from pathlib import Path

import numpy as np
import pytest

from jarvis.bus import EventBus
from jarvis.contracts import AgentFinished, ListeningChanged, TranscriptionChanged
from jarvis.speech.audio_player import SAMPLE_RATE
from jarvis.speech.cues import Cues
from tests.turns.fakes import settle

GLASS = Path("/System/Library/Sounds/Glass.aiff")
TINK = Path("/System/Library/Sounds/Tink.aiff")


def cues(off: Path | str = "derived", gain_db: float = -6) -> Cues:
    bus = EventBus(asyncio.get_running_loop())
    return Cues(GLASS, off, gain_db, bus, lambda samples: None, True)


async def run_cues(*events, transcription_sound: bool = True) -> tuple[Cues, list[np.ndarray]]:
    bus = EventBus(asyncio.get_running_loop())
    played: list[np.ndarray] = []
    player = Cues(GLASS, "derived", -6, bus, played.append, transcription_sound)
    task = asyncio.create_task(player.run())
    await settle()
    for event in events:
        bus.publish(event)
    await settle()
    task.cancel()
    return player, played


def gate(muted: bool, reason: str) -> ListeningChanged:
    return ListeningChanged(ts=0.0, muted=muted, reason=reason)


def mode(on: bool, source: str) -> TranscriptionChanged:
    return TranscriptionChanged(ts=0.0, on=on, source=source)


async def test_the_on_cue_decodes_to_the_players_rate_and_gain():
    full = cues(gain_db=0).on
    quiet = cues(gain_db=-6).on
    assert full.dtype == np.float32
    assert len(full) == pytest.approx(1.65 * SAMPLE_RATE, abs=0.05 * SAMPLE_RATE)
    assert np.abs(quiet).max() == pytest.approx(np.abs(full).max() * 10 ** (-6 / 20), rel=1e-3)


async def test_the_derived_off_cue_is_the_on_cue_a_minor_third_lower():
    player = cues()
    assert player.off.dtype == np.float32
    assert len(player.off) / len(player.on) == pytest.approx(2 ** (3 / 12), rel=1e-3)


async def test_an_off_file_is_decoded_as_given():
    assert len(cues(TINK).off) == pytest.approx(0.56 * SAMPLE_RATE, abs=0.02 * SAMPLE_RATE)


async def test_the_name_and_the_owners_unmute_play_the_on_cue():
    player, played = await run_cues(gate(False, "name"), gate(False, "owner"))
    assert [len(samples) for samples in played] == [len(player.on)] * 2


async def test_a_finished_agent_plays_nothing():
    _, played = await run_cues(AgentFinished(ts=0.0, agent_id="a" * 32, name="tea", report="Done."))
    assert played == []


async def test_the_chime_plays_the_on_cue():
    played: list[np.ndarray] = []
    player = Cues(GLASS, "derived", -6, EventBus(asyncio.get_running_loop()), played.append, True)
    player.chime()
    assert [len(samples) for samples in played] == [len(player.on)]


async def test_the_owners_mute_plays_the_off_cue():
    player, played = await run_cues(gate(True, "owner"))
    assert [len(samples) for samples in played] == [len(player.off)]


async def test_the_gates_other_closings_play_nothing():
    _, played = await run_cues(
        *(gate(True, reason) for reason in ("idle", "said_for_else", "transcribe", "resume"))
    )
    assert played == []


async def test_transcription_on_plays_on_and_its_key_end_plays_off():
    player, played = await run_cues(mode(True, "key"), mode(False, "key"))
    on, off = len(player.on), len(player.off)
    assert [len(samples) for samples in played] == [on, off]


async def test_a_silent_transcription_plays_no_cue_at_start_or_end():
    _, played = await run_cues(mode(True, "key"), mode(False, "key"), transcription_sound=False)
    assert played == []


async def test_a_silent_transcription_leaves_the_listening_cues():
    player, played = await run_cues(
        gate(False, "name"), gate(True, "owner"), mode(True, "key"), transcription_sound=False
    )
    assert [len(samples) for samples in played] == [len(player.on), len(player.off)]


async def test_the_name_ending_transcription_plays_the_on_cue_alone():
    player, played = await run_cues(gate(False, "name"), mode(False, "unmute"))
    assert [len(samples) for samples in played] == [len(player.on)]


async def test_a_failing_play_leaves_the_task_running():
    bus = EventBus(asyncio.get_running_loop())
    calls: list[int] = []

    def play(samples: np.ndarray):
        calls.append(1)
        raise RuntimeError("no stream")

    task = asyncio.create_task(Cues(GLASS, "derived", -6, bus, play, True).run())
    await settle()
    for _ in range(2):
        bus.publish(gate(False, "name"))
    await settle()
    assert len(calls) == 2
    assert not task.done()
    task.cancel()
