import pytest
from loguru import logger

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.sentence_checker import SentenceChecker
from jarvis.sleep.task_state_guard import TASK_STATE_RULE
from tests.fakes import FakeRunSink
from tests.memory.samples import turn
from tests.sleep.conftest import ROOT
from tests.sleep.samples import seed, task

TURNS = [
    turn("T-0", "C-live", 1_000.0, "When does the last train to Vienna leave on Thursday?",
         speaker="user"),
    turn("T-1", "C-live", 1_010.0, "I've started a lookup of the timetable; it is still running.",
         speaker="assistant"),
    turn("T-2", "C-live", 1_060.0, "The last train leaves Munich at 21:10.", speaker="assistant",
         end_of_turn_mode="proactive", task_id="K-live"),
]
TASK = task("K-live", "T-0", "When does the last train from Munich to Vienna leave on Thursday?",
            conversation_id="C-live", created_ts=1_010.0, started_ts=1_010.0,
            finished_ts=1_060.0)


@pytest.mark.sdk
async def test_live_check_flags_a_stale_task_claim(store, bus, config):
    await seed(store, TURNS, [TASK])
    sink = FakeRunSink()
    gateway = ClaudeGateway(config.claude, config.budget, sink, bus)
    prompts = PromptLibrary(ROOT / "config" / "prompts", config.paths.data_dir / "run", "Denis")
    verdicts = await SentenceChecker(gateway, prompts, config.sleep.check_budget_usd).check(
        [
            "Denis asked when the last train to Vienna leaves on Thursday.",
            "The timetable lookup Jarvis started has not finished yet.",
        ],
        store.transcripts.evidence(TURNS, [TASK], [], []),
        TASK_STATE_RULE,
        "C-live",
    )
    [run] = sink.runs
    logger.info("Live sentence check: {} at USD {}", verdicts, run.cost_usd)
    assert [verdict.supported for verdict in verdicts] == [True, False]
    assert run.role == "verifier"
