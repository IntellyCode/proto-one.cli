import pytest
from loguru import logger

from jarvis.contracts import Person
from jarvis.sdk import ClaudeGateway
from jarvis.sleep import SleepAgent
from jarvis.workers.escalation_result import EscalationResult
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.sleep.marker_samples import LZ, gists, mark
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

MAYA = Person(
    person_id="PN-M", name="Maya", guest_number=1, created_ts=1.0, last_spoken_ts=None
)

MAYA_LINES = [
    ("user", "Maya, did you sort out the trip to Lisbon?"),
    ("user", "I booked the flights to Lisbon for March."),
    ("user", "That was me, actually, Maya only booked the hotel."),
    ("assistant", "I have both in mind now."),
    ("user", "Good. And the conference badge?"),
    ("assistant", "Maya collected it at the desk."),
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
    report = await SleepAgent(gateway, store, bus, owner(), config, escalate).ingest("C-live")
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
    report = await SleepAgent(gateway, store, bus, owner(), config, escalate).ingest(LZ)
    [fact] = await store.memories.by_kind(["fact"])
    logger.info("Live marker fact: {} {} (USD {:.4f})", fact.text, fact.attrs, report.cost_usd)
    assert "Moreau" in fact.text and "Overconcentration" in fact.text
    assert fact.attrs["source_note_ids"] == [marker.id]


@pytest.mark.sdk
async def test_live_pass_names_a_speaker_correction(store, bus, config):
    await store.persons.add(MAYA)
    turns = [
        turn(
            f"T-{i + 1}",
            "C-MAYA",
            3_000.0 + 10 * i,
            text,
            speaker=speaker,
            person_id="PN-M" if i == 1 else None,
        )
        for i, (speaker, text) in enumerate(MAYA_LINES)
    ]
    await seed(store, turns)
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    report = await SleepAgent(gateway, store, bus, owner(), config, escalate).ingest("C-MAYA")
    assert report.ingested
    assert (await store.turns.get("T-2")).person_id == "owner"
    facts = [memory.text for memory in await store.memories.by_kind(["fact"])]
    assert not any("Maya" in text and "booked the flights" in text for text in facts)
