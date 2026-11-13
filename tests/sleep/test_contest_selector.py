from jarvis.sleep.contest_selector import ContestSelector
from jarvis.sleep.fact_draft import FactDraft
from tests.memory.samples import add


def draft(text: str) -> FactDraft:
    return FactDraft(text=text, subject="habits", importance=6, source_turn_ids=["T-1"])


async def test_select_of_no_drafts_returns_nothing(store):
    assert await ContestSelector(store).select([]) == ([], [])


async def test_a_draft_near_a_stored_fact_is_contested(store):
    [old_id] = await store.memories.apply(
        [add("fact", "Denis drinks green tea every morning", attrs={"subject": "habits"})],
        "sleep_agent",
        "S-0",
    )
    contested, unconditional = await ContestSelector(store).select(
        [draft("Denis drinks green tea every morning")]
    )
    assert [candidate.index for candidate in contested] == [0]
    assert [memory.id for memory in contested[0].stored] == [old_id]
    assert unconditional == []


async def test_a_draft_with_no_neighbour_is_unconditional(store):
    contested, unconditional = await ContestSelector(store).select(
        [draft("Quantum chromodynamics binds the quarks.")]
    )
    assert contested == []
    assert unconditional == [0]


async def test_an_earlier_draft_of_the_same_kind_contests_the_later_one(store):
    text = "Denis drinks green tea every morning"
    contested, unconditional = await ContestSelector(store).select([draft(text), draft(text)])
    assert unconditional == [0]
    assert [(candidate.index, candidate.batch) for candidate in contested] == [(1, [0])]
