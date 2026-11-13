import time

import pytest

from jarvis.contracts import TurnSignal
from jarvis.sleep.gist_long_pass import USES_KEY, GistLongPass
from tests.memory.samples import turn
from tests.sleep.gist_samples import (
    AMBIGUITY,
    ELLSBERG,
    KMM,
    KNIGHT,
    RISK,
    TEXT,
    payload,
    set_column,
    stored_gist,
)
from tests.sleep.samples import reply, verdicts

CONCEPT = "Ambiguity is doubt about the odds. Ellsberg showed people prefer known odds."
ADDED = "The smooth model separates the two."
DAY_S = 86_400.0


@pytest.fixture
def long_pass(store, reader, writer, verifier, gateway, config) -> GistLongPass:
    return GistLongPass(store, reader, writer, verifier, gateway, config.memory)


async def concept_with_three_works(store, reader) -> str:
    concept = await stored_gist(store, reader.read(AMBIGUITY), CONCEPT)
    await set_column(store, concept, created_ts=time.time() - DAY_S)
    for path in (KNIGHT, ELLSBERG, KMM):
        await stored_gist(store, reader.read(path))
    return concept


async def test_changed_page_is_reverified_and_annotated(long_pass, store, gateway, reader, wiki):
    gist_id = await stored_gist(store, reader.read(KNIGHT))
    (wiki / KNIGHT).write_text((wiki / KNIGHT).read_text() + "\nA new line.\n")
    gateway.script("verifier", reply(verdicts(2)))
    await long_pass.run()
    [gist] = await store.memories.get([gist_id])
    sha = reader.read(KNIGHT).sha256
    assert (gist.status, gist.attrs["verified_sha256"], gist.attrs["page_sha256"]) == (
        "active",
        sha,
        sha,
    )
    assert len(gateway.opens) == 1


async def test_rewritten_gist_supersedes_and_unverified_gist_is_archived(
    long_pass, store, gateway, reader, wiki
):
    rewritten = await stored_gist(store, reader.read(KNIGHT))
    failed = await stored_gist(store, reader.read(ELLSBERG))
    for path in (KNIGHT, ELLSBERG):
        (wiki / path).write_text((wiki / path).read_text() + "\nA new line.\n")
    gateway.script("verifier", reply(verdicts(2, unsupported=[1])))
    gateway.script("sleep_agent", reply(payload("Knight wrote the book in 1921.")))
    gateway.script("verifier", reply(verdicts(1)))
    gateway.script("verifier", reply(verdicts(2, unsupported=[0])))
    gateway.script("sleep_agent", reply(payload("Ellsberg wrote in 1961.")))
    gateway.script("verifier", reply(verdicts(1, unsupported=[0])))
    await long_pass.run()
    successor = await store.memories.active_gist(KNIGHT)
    assert successor.supersedes_id == rewritten
    assert successor.text == "Knight wrote the book in 1921."
    [gone] = await store.memories.get([failed])
    assert gone.status == "archived"


async def test_gist_of_a_removed_page_is_archived(long_pass, store, gateway, reader, wiki):
    gist_id = await stored_gist(store, reader.read(KNIGHT))
    (wiki / KNIGHT).unlink()
    await long_pass.run()
    [gist] = await store.memories.get([gist_id])
    assert gist.status == "archived"
    assert gateway.opens == []


async def test_concept_delta_keeps_every_verified_sentence(long_pass, store, gateway, reader):
    concept = await concept_with_three_works(store, reader)
    gateway.script("sleep_agent", reply(payload(f"{CONCEPT} {ADDED}", relation=None)))
    gateway.script("verifier", reply(verdicts(3)))
    await long_pass.run()
    revised = await store.memories.active_gist(AMBIGUITY)
    assert revised.supersedes_id == concept
    assert revised.text == f"{CONCEPT} {ADDED}"
    [opened] = [opened for opened in gateway.opens if opened["role"] == "sleep_agent"]
    assert (opened["effort"], opened["system_prompt"].name) == ("medium", "gist_revise.md")


async def test_a_rewrite_that_keeps_every_sentence_is_accepted_whatever_it_adds(
    long_pass, store, gateway, reader
):
    concept = await concept_with_three_works(store, reader)
    added = "Sentence three. Sentence four. Sentence five. Sentence six."
    gateway.script("sleep_agent", reply(payload(f"{CONCEPT} {added}", relation=None)))
    gateway.script("verifier", reply(verdicts(6)))
    await long_pass.run()
    revised = await store.memories.active_gist(AMBIGUITY)
    assert revised.supersedes_id == concept
    assert revised.text == f"{CONCEPT} {added}"


async def test_revision_that_drops_a_sentence_is_refused(long_pass, store, gateway, reader):
    concept = await concept_with_three_works(store, reader)
    gateway.script("sleep_agent", reply(payload(f"Ambiguity is doubt about the odds. {ADDED}")))
    await long_pass.run()
    assert (await store.memories.active_gist(AMBIGUITY)).id == concept
    assert [opened["role"] for opened in gateway.opens] == ["sleep_agent"]


async def test_two_new_works_leave_the_concept_alone(long_pass, store, gateway, reader):
    concept = await stored_gist(store, reader.read(AMBIGUITY), CONCEPT)
    await set_column(store, concept, created_ts=time.time() - DAY_S)
    for path in (KNIGHT, ELLSBERG):
        await stored_gist(store, reader.read(path))
    await long_pass.run()
    assert gateway.opens == []


async def test_cap_archives_the_lowest_retention_times_importance_work_gist(
    store, reader, writer, verifier, gateway, config
):
    memory = config.memory.model_copy(update={"work_gist_cap": 2})
    capped = GistLongPass(store, reader, writer, verifier, gateway, memory)
    keep_a = await stored_gist(store, reader.read(KNIGHT))
    weak = await stored_gist(store, reader.read(ELLSBERG))
    keep_b = await stored_gist(store, reader.read(KMM))
    await set_column(store, weak, importance=0.2)
    await stored_gist(store, reader.read(RISK))
    await capped.run()
    statuses = {gist.id: gist.status for gist in await store.memories.get([keep_a, weak, keep_b])}
    assert statuses == {keep_a: "active", weak: "archived", keep_b: "active"}


async def test_used_gist_without_correction_is_scheduled_for_review(
    long_pass, store, reader
):
    used = await stored_gist(store, reader.read(KNIGHT))
    corrected = await stored_gist(store, reader.read(ELLSBERG))
    await store.conversations.open("C-1", 5_000.0)
    for record in [
        turn("T-1", "C-1", 5_000.0, "Who was Knight?", speaker="user", injected_ids=[]),
        turn("T-2", "C-1", 5_010.0, TEXT, injected_ids=[used]),
        turn("T-3", "C-1", 5_020.0, "Thanks.", speaker="user", injected_ids=[]),
        turn("T-4", "C-1", 5_030.0, TEXT, injected_ids=[corrected]),
        turn("T-5", "C-1", 5_040.0, "No, that is wrong.", speaker="user", injected_ids=[]),
    ]:
        await store.turns.append(record)
    await store.personality.append_signals(
        [TurnSignal(turn_id="T-5", signal="challenge", confidence=0.9, detector="test", ts=5_041.0)]
    )
    await long_pass.run()
    [scheduled, unscheduled] = await store.memories.get([used, corrected])
    assert scheduled.attrs["next_review_ts"] == 5_010.0 + DAY_S
    assert unscheduled.attrs["next_review_ts"] is None
    assert float(await store.kv.get(USES_KEY)) == 5_030.0


async def test_reviews_read_kept_turns(long_pass, store, reader):
    used = await stored_gist(store, reader.read(KNIGHT))
    await store.conversations.open("C-1", 5_000.0)
    for record in [
        turn("T-1", "C-1", 5_000.0, "Who was Knight?", speaker="user", injected_ids=[]),
        turn("T-2", "C-1", 5_010.0, TEXT, injected_ids=[used]),
        turn("T-3", "C-1", 5_020.0, "No, that is wrong.", speaker="user", off_record=True,
             injected_ids=[]),
    ]:
        await store.turns.append(record)
    await store.personality.append_signals(
        [
            TurnSignal(
                turn_id="T-3", signal="challenge", confidence=0.9, detector="test", ts=5_021.0
            )
        ]
    )
    await long_pass.run()
    [scheduled] = await store.memories.get([used])
    assert scheduled.attrs["next_review_ts"] == 5_010.0 + DAY_S
