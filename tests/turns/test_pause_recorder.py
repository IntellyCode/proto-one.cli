from pathlib import Path

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_recorder import RULE_VERSION, PauseRecorder
from tests.turns.fakes import (
    FakeConversationStore,
    FakeTurnLog,
    RecordingBus,
)

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
START = 1_000_000.0


def recorder() -> PauseRecorder:
    clock = ConversationClock(RecordingBus(), FakeConversationStore(), FakeTurnLog())
    return PauseRecorder(clock)


async def commit(pauses: PauseRecorder, at: float, turn_id: str = "T-1"):
    pauses.open(at - 0.4)
    await pauses.close(at, "commit", "confident", turn_id, "committed")


async def test_a_resumed_pause_is_logged_at_once_with_its_ticks(closed_pauses):
    pauses = recorder()
    pauses.open(START)
    pauses.tick({"action": "wait"})
    assert (pauses.started_ts, pauses.n_ticks) == (START, 1)
    await pauses.close(START + 0.5, "resume", None, None, "user_resumed")
    (line,) = closed_pauses.lines
    assert (line["verdict"], line["turn"], line["outcome"]) == ("resume", "None", "user_resumed")
    assert (line["gap_s"], line["ticks"], line["rule"]) == ("0.50", "1", RULE_VERSION)


async def test_a_committed_pause_is_logged_once_the_answer_begins(closed_pauses):
    pauses = recorder()
    await commit(pauses, START + 0.4)
    await pauses.watch(START + 0.8, False)
    assert closed_pauses.lines == []
    pauses.answered()
    await pauses.watch(START + 0.9, False)
    (line,) = closed_pauses.lines
    assert (line["outcome"], line["turn"]) == ("committed", "T-1")
    assert not await pauses.resume(START + 1.0, False)


async def test_the_first_playing_tick_logs_the_reply_latency_and_the_pause(closed_pauses):
    pauses = recorder()
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="DEBUG")
    await commit(pauses, START + 0.4)
    await pauses.watch(START + 1.0, False)
    await pauses.watch(START + 1.6, True)
    await pauses.watch(START + 1.7, True)
    logger.remove(sink)
    assert [line.rsplit(" ", 1)[1] for line in lines if line.startswith("Reply audio")] == [
        "after_s=1.60"
    ]
    assert [line["outcome"] for line in closed_pauses.lines] == ["committed"]


async def test_a_resume_before_the_answer_begins_logs_a_false_commit(closed_pauses):
    pauses = recorder()
    await commit(pauses, START + 0.4)
    assert await pauses.resume(START + 1.5, False)
    (line,) = closed_pauses.lines
    assert (line["outcome"], line["gap_s"]) == ("committed_then_resumed", "1.50")
    assert not await pauses.resume(START + 1.6, False)


async def test_taking_the_turn_back_after_the_answer_began_ends_it_as_committed(closed_pauses):
    pauses = recorder()
    await commit(pauses, START)
    pauses.answered()
    await pauses.taken_back(START + 1.66, False)
    assert [line["outcome"] for line in closed_pauses.lines] == ["committed"]


async def test_taking_the_turn_back_before_the_answer_began_is_a_resume(closed_pauses):
    pauses = recorder()
    await commit(pauses, START)
    await pauses.taken_back(START + 0.3, False)
    assert [line["outcome"] for line in closed_pauses.lines] == ["committed_then_resumed"]


async def test_a_playing_answer_ends_the_resume_window(closed_pauses):
    pauses = recorder()
    await commit(pauses, START + 0.4)
    assert not await pauses.resume(START + 0.6, True)
    assert closed_pauses.lines == []
