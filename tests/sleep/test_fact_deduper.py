import pytest

from jarvis.sleep.fact_deduper import THROUGH_KEY, FactDeduper
from tests.memory.samples import add
from tests.sleep.samples import reply


@pytest.fixture
def deduper(gateway, store, prompts, config) -> FactDeduper:
    return FactDeduper(gateway, store, prompts, config.sleep)


async def facts(store, *texts: str) -> list[str]:
    return await store.memories.apply(
        [add("fact", text, attrs={"subject": "home"}) for text in texts], "sleep_agent", "S-0"
    )


def decision(op: str, target_id: str | None = None, text: str | None = None) -> dict:
    return {
        "decisions": [
            {"candidate_index": 0, "op": op, "target_id": target_id, "text": text}
        ]
    }


async def test_repeated_fact_is_archived(deduper, store, gateway, config):
    older, newer, other = await facts(
        store, "Alex lives in Munich", "Alex lives in Munich", "The bus leaves at six"
    )
    gateway.script("sleep_agent", reply(decision("none")))
    await deduper.run()
    [opened] = gateway.opens
    assert (opened["role"], opened["effort"], opened["max_turns"]) == ("sleep_agent", "medium", 1)
    assert opened["max_budget_usd"] == config.sleep.dedup_budget_usd
    assert opened["system_prompt"].name == "sleep_ops.md"
    [message] = gateway.sessions[0].prompts
    assert f"[0] fact about home: Alex lives in Munich\n    existing [{newer}]" in message
    statuses = {m.id: m.status for m in await store.memories.get([older, newer, other])}
    assert statuses == {older: "archived", newer: "active", other: "active"}
    stored = await store.memories.get([older])
    assert float(await store.kv.get(THROUGH_KEY)) >= stored[0].created_ts


async def test_update_merges_into_the_neighbour_and_archives_the_candidate(
    deduper, store, gateway
):
    older, newer = await facts(store, "Alex lives in Munich", "Alex lives in Munich")
    gateway.script(
        "sleep_agent", reply(decision("update", newer, "Alex lives in Munich, Germany"))
    )
    await deduper.run()
    [fact] = await store.memories.by_kind(["fact"])
    assert (fact.text, fact.supersedes_id) == ("Alex lives in Munich, Germany", newer)
    assert (await store.memories.get([older]))[0].status == "archived"


async def test_target_outside_the_neighbours_is_dropped(deduper, store, gateway):
    await facts(store, "Alex lives in Munich", "Alex lives in Munich")
    gateway.script("sleep_agent", reply(decision("archive", "M-unknown")))
    await deduper.run()
    assert len(await store.memories.by_kind(["fact"])) == 2


async def test_facts_before_the_watermark_make_no_query(deduper, store, gateway):
    await facts(store, "Alex lives in Munich", "Alex lives in Munich")
    gateway.script("sleep_agent", reply(decision("add")))
    await deduper.run()
    await deduper.run()
    assert len(gateway.opens) == 1
