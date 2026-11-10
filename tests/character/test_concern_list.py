from jarvis.character.concern_list import ConcernList
from tests.character.samples import trait
from tests.fakes.owner import owner


async def test_concerns_list_the_seven_commitments_and_the_fixed_concerns(store, core):
    concerns = await ConcernList(core, store.personality, owner()).concerns()
    assert list(concerns) == [
        *(f"K-commit-{n}" for n in range(1, 8)),
        "K-understand",
        "K-owner",
        "K-craft",
    ]
    assert concerns["K-commit-2"].startswith("I change my mind for evidence, not for pressure.")
    assert "Denis" in concerns["K-owner"]


async def test_an_active_interest_adds_its_concern(store, core):
    interest = trait("TR-9", "interest", "Lately I keep returning to sovereign spreads.", 1.0)
    await store.personality.upsert_traits([interest])
    rendered = await ConcernList(core, store.personality, owner()).render()
    assert "K-interest-TR-9: Lately I keep returning to sovereign spreads." in rendered.splitlines()
