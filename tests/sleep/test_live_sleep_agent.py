import pytest
from loguru import logger

from jarvis.sdk import ClaudeGateway
from jarvis.sleep import SleepAgent
from jarvis.workers.escalation_result import EscalationResult
from tests.fakes import FakeRunSink
from tests.memory.samples import turn
from tests.sleep.marker_samples import LZ, gists, links, mark
from tests.sleep.samples import seed

LINES = [
    ("user", "I finally booked the train to Vienna for the conference next Thursday."),
    ("assistant", "Good. Is that the ambiguity workshop at the university?"),
    ("user", "Yes, I present the sovereign spreads paper there on Friday morning."),
    ("assistant", "Then Thursday evening is free to rehearse the talk."),
    ("user", "Right, I will rehearse it in the hotel."),
]

PAPER_LINES = [
    ("user", "Let's go back to the Varga and Moreau paper on overconcentration."),
    ("assistant", "The one that ties home bias to ambiguity about foreign returns."),
    ("user", "Could you please remember that Moreau is the main author?"),
    ("assistant", "I'll remember that."),
]


async def escalate(request):
    return EscalationResult(
        escalation_id=request.escalation_id, answer="No answer in this test.", cost_usd=0.0
    )


@pytest.mark.sdk
async def test_live_pass_ingests_one_episode(store, bus, config):
    await seed(
        store,
        [
            turn(f"T-{i}", "C-live", 1_000.0 + 10 * i, text, speaker=speaker)
            for i, (speaker, text) in enumerate(LINES)
        ],
    )
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    report = await SleepAgent(gateway, store, bus, config, escalate).ingest("C-live")
    assert report.ingested
    [episode] = await store.memories.by_kind(["episode"])
    assert episode.attrs["n_turns"] == 5


@pytest.mark.sdk
async def test_live_pass_resolves_denis_example_into_a_fact_about_the_paper(store, bus, config):
    paper, _ = await gists(store)
    turns = [
        turn(f"T-L{i}", LZ, 5_000.0 + 10 * i, text, speaker=speaker)
        for i, (speaker, text) in enumerate(PAPER_LINES)
    ]
    await seed(store, turns)
    marker = await mark(store, turns[2], hint="the main author of the paper")
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    report = await SleepAgent(gateway, store, bus, config, escalate).ingest(LZ)
    [fact] = await store.memories.by_kind(["fact"])
    logger.info("Live marker fact: {} {} (USD {:.4f})", fact.text, fact.attrs, report.cost_usd)
    assert "Moreau" in fact.text and "Overconcentration" in fact.text
    assert fact.attrs["source_note_ids"] == [marker.id]
    assert (marker.id, fact.id, "resolved_as") in await links(store)
    assert (fact.id, paper, "relates_to") in await links(store)
