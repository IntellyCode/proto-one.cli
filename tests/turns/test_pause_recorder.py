from pathlib import Path

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_recorder import RULE_VERSION, PauseRecorder
from tests.turns.fakes import (
    FakeConversationStore,
    FakePauseLog,
    FakeTurnLog,
    RecordingBus,
)

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
START = 1_000_000.0


def recorder() -> tuple[PauseRecorder, FakePauseLog]:
    log = FakePauseLog()
    clock = ConversationClock(
        DEFAULTS.turns, RecordingBus(), FakeConversationStore(), FakeTurnLog()
    )
    return PauseRecorder(log, clock), log


async def commit(pauses: PauseRecorder, at: float, turn_id: str = "T-1"):
    pauses.open(at - 0.4)
    await pauses.close(at, "commit", "confident", turn_id, "committed")


async def test_a_resumed_pause_is_written_at_once_with_its_ticks():
    pauses, log = recorder()
    pauses.open(START)
    pauses.tick({"action": "wait"})
    assert (pauses.started_ts, pauses.n_ticks) == (START, 1)
    await pauses.close(START + 0.5, "resume", None, None, "user_resumed")
    (record,) = log.records
    assert (record.verdict, record.outcome, record.turn_id) == ("resume", "user_resumed", None)
    assert (record.started_ts, record.ended_ts) == (START, START + 0.5)
    assert [t["action"] for t in record.ticks] == ["wait"]
    assert record.rule_version == RULE_VERSION


async def test_a_committed_pause_is_written_once_the_answer_begins():
    pauses, log = recorder()
    await commit(pauses, START + 0.4)
    await pauses.watch(START + 0.8, False)
    assert log.records == []
    pauses.answered()
    await pauses.watch(START + 0.9, False)
    (record,) = log.records
    assert (record.outcome, record.turn_id) == ("committed", "T-1")
    assert not await pauses.resume(START + 1.0, False)


async def test_the_first_playing_tick_logs_the_reply_latency_and_writes_the_pause():
    pauses, log = recorder()
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]))
    await commit(pauses, START + 0.4)
    await pauses.watch(START + 1.0, False)
    await pauses.watch(START + 1.6, True)
    await pauses.watch(START + 1.7, True)
    logger.remove(sink)
    assert [line for line in lines if line.startswith("Reply audio")] == [
        "Reply audio 1.60 s after the owner stopped speaking"
    ]
    assert [record.outcome for record in log.records] == ["committed"]


async def test_a_resume_before_the_answer_begins_writes_a_false_commit():
    pauses, log = recorder()
    await commit(pauses, START + 0.4)
    assert await pauses.resume(START + 1.5, False)
    (record,) = log.records
    assert (record.outcome, record.ended_ts) == ("committed_then_resumed", START + 1.5)
    assert not await pauses.resume(START + 1.6, False)


async def test_taking_the_turn_back_after_the_answer_began_ends_it_as_committed():
    pauses, log = recorder()
    await commit(pauses, START)
    pauses.answered()
    await pauses.taken_back(START + 1.66, False)
    assert [record.outcome for record in log.records] == ["committed"]


async def test_taking_the_turn_back_before_the_answer_began_is_a_resume():
    pauses, log = recorder()
    await commit(pauses, START)
    await pauses.taken_back(START + 0.3, False)
    assert [record.outcome for record in log.records] == ["committed_then_resumed"]


async def test_a_playing_answer_ends_the_resume_window():
    pauses, log = recorder()
    await commit(pauses, START + 0.4)
    assert not await pauses.resume(START + 0.6, True)
    assert log.records == []

