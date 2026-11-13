from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_audio_store import PauseAudioStore
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.pause_sample import PauseSample
from tests.turns.fakes import (
    FakeConversationStore,
    FakePauseLog,
    FakeSpeechInput,
    FakeTurnLog,
    RecordingBus,
    pause,
    tokens,
)
from tests.turns.samples import WORKED_EOT

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = DEFAULTS.turns.model_copy(
    update={"eot": DEFAULTS.turns.eot.model_copy(update=WORKED_EOT)}
)
START = 1_000_000.0


def recorder(audio_store=None, **eot: object) -> tuple[PauseRecorder, FakePauseLog]:
    config = TURNS.model_copy(update={"eot": TURNS.eot.model_copy(update=eot)})
    log = FakePauseLog()
    clock = ConversationClock(config, RecordingBus(), FakeConversationStore(), FakeTurnLog())
    window = config.eot.resume_window_ms
    return PauseRecorder(config, FakeSpeechInput(), log, clock, audio_store, window), log


async def commit(pauses: PauseRecorder, at: float, turn_id: str = "T-1"):
    pauses.open(at - 0.6)
    await pauses.close(at, "commit", "confident", turn_id, "committed")


async def test_a_resumed_pause_is_written_at_once_with_its_ticks():
    pauses, log = recorder()
    pauses.open(START)
    pauses.tick({"action": "wait"})
    pauses.tick({"action": "hold"})
    assert (pauses.started_ts, pauses.n_ticks) == (START, 2)
    await pauses.close(START + 0.5, "resume", None, None, "user_resumed")
    (record,) = log.records
    assert (record.verdict, record.outcome, record.turn_id) == ("resume", "user_resumed", None)
    assert (record.started_ts, record.ended_ts) == (START, START + 0.5)
    assert [t["action"] for t in record.ticks] == ["wait", "hold"]
    assert (record.mode, record.rule_version, record.audio_path) == ("normal", "eot-3", None)


async def test_a_committed_pause_waits_for_its_window_and_the_answer_and_is_censored():
    pauses, log = recorder()
    await commit(pauses, START + 0.6)
    await pauses.watch(START + 0.8, False)
    await pauses.watch(START + 1.0, True)
    await pauses.watch(START + 2.2, False)
    assert log.records == []
    pauses.answered()
    await pauses.watch(START + 2.3, False)
    (record,) = log.records
    assert (record.outcome, record.turn_id, record.censored) == ("committed", "T-1", True)
    assert not await pauses.resume(START + 2.4)


async def test_an_uncensored_end_and_a_resume_inside_the_window():
    pauses, log = recorder()
    await commit(pauses, START + 0.6)
    pauses.answered()
    await pauses.watch(START + 2.2, False)
    await commit(pauses, START + 3.6, "T-2")
    assert await pauses.resume(START + 5.0)
    first, second = log.records
    assert (first.outcome, first.censored) == ("committed", False)
    assert (second.outcome, second.ended_ts) == ("committed_then_resumed", START + 5.0)
    assert not await pauses.resume(START + 5.1)


async def test_resume_after_the_window_leaves_the_pause_to_the_watch():
    pauses, log = recorder()
    await commit(pauses, START + 0.6)
    assert not await pauses.resume(START + 2.2)
    assert log.records == []


async def test_speech_after_the_window_before_the_answer_is_an_uncensored_false_commit():
    pauses, log = recorder()
    await commit(pauses, START)
    await pauses.watch(START + 0.5, True)
    await pauses.taken_back(START + 1.66)
    (record,) = log.records
    assert (record.outcome, record.ended_ts) == ("committed_then_resumed", START + 1.66)
    assert not record.censored


async def test_speech_after_the_window_once_the_answer_began_leaves_the_commit():
    pauses, log = recorder()
    await commit(pauses, START)
    pauses.answered()
    await pauses.taken_back(START + 1.66)
    assert log.records == []
    await pauses.watch(START + 1.7, False)
    assert [record.outcome for record in log.records] == ["committed"]


async def test_the_window_is_the_one_given():
    config = TURNS
    log = FakePauseLog()
    clock = ConversationClock(config, RecordingBus(), FakeConversationStore(), FakeTurnLog())
    pauses = PauseRecorder(config, FakeSpeechInput(), log, clock, None, 2000.0)
    await commit(pauses, START)
    assert await pauses.resume(START + 1.9)


async def test_store_audio_saves_the_last_8_s(tmp_path):
    pauses, log = recorder(PauseAudioStore(tmp_path, 10), store_audio=True)
    pauses.open(START)
    await pauses.close(START + 0.5, "resume", None, None, "user_resumed")
    (record,) = log.records
    assert record.audio_path == str(tmp_path / f"{record.pause_id}.flac")


async def test_patient_mode_saves_the_audio_with_store_audio_off(tmp_path):
    pauses, log = recorder(PauseAudioStore(tmp_path, 10), store_audio=False, mode="patient")
    pauses.open(START)
    await pauses.close(START + 0.5, "resume", None, None, "user_resumed")
    assert log.records[0].audio_path is not None


async def test_a_pause_stores_its_tokens_once():
    pauses, log = recorder()
    pauses.open(START)
    spoken = tokens(" ".join(f"w{i}" for i in range(50)), START)
    for _ in range(30):
        pauses.tick({"action": "wait", "token_count": len(spoken)}, spoken)
    await pauses.close(START + 3.0, "resume", None, None, "user_resumed")
    (record,) = log.records
    holders = [tick for tick in record.ticks if "tokens" in tick]
    assert len(holders) == 1
    assert len(holders[0]["tokens"]) == 50
    assert all(tick["token_count"] == 50 for tick in record.ticks)


async def test_old_rows_with_tokens_per_tick_still_load():
    record = pause("committed", 0.9, text="what is the plan?")
    tick = record.ticks[0]
    old = record.model_copy(update={"ticks": [tick, {**tick, "ts": tick["ts"] + 0.1}]})
    sample = PauseSample.from_record(old)
    assert sample is not None
    assert sample.features.closing_mark == "question"
