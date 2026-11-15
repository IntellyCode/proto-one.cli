from jarvis.character.concern_list import ConcernList
from tests.character.samples import trait
from tests.fakes.owner import owner


async def test_an_active_interest_adds_its_concern(store, core):
    interest = trait("TR-9", "interest", "Lately I keep returning to sovereign spreads.", 1.0)
    await store.personality.upsert_traits([interest])
    rendered = await ConcernList(core, store.personality, owner()).render()
    assert "K-interest-TR-9: Lately I keep returning to sovereign spreads." in rendered.splitlines()
