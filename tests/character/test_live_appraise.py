import pytest
from loguru import logger

from jarvis.character.appraise_pass import AppraisePass
from jarvis.character.character_seeder import CharacterSeeder
from jarvis.character.concern_list import ConcernList
from jarvis.sdk import ClaudeGateway
from tests.character.samples import seed_turns, turn
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner

LINES = [
    ("user", "What is the weakest link in the claim that elections raise sovereign spreads?"),
    ("assistant", "Both wiki pages rest on one unstated assumption: that investors learn the "
                  "winner only on election day. Drop it and the spread effect has no timing."),
    ("user", "Oh, that's exactly it. So one assumption carries both papers?"),
    ("assistant", "Yes. One timing assumption gives the jump and the reversal in both."),
]


@pytest.mark.sdk
async def test_live_appraisal_of_a_short_conversation(store, bus, config, prompts, core, clock):
    await CharacterSeeder(store, core, owner(), config, clock).seed()
    await seed_turns(
        store,
        [
            turn(f"T-{n}", "C-live", 1_000.0 + 10 * n, words, speaker=speaker)
            for n, (speaker, words) in enumerate(LINES)
        ],
    )
    sink = FakeRunSink()
    gateway = ClaudeGateway(config.claude, config.budget, sink, bus)
    concerns = ConcernList(core, store.personality, owner())
    appraiser = AppraisePass(store, gateway, prompts, concerns, owner(), config, clock)
    stored = await appraiser.run("C-live")
    for appraisal in stored:
        logger.info("Live appraisal: {}", appraisal.model_dump_json())
    logger.info("Live appraisal cost: {} USD", sum(run.cost_usd or 0.0 for run in sink.runs))
    assert 1 <= len(stored) <= 6
    assert {appraisal.source_kind for appraisal in stored} <= {"conversation"}
    assert all(appraisal.reason for appraisal in stored)
