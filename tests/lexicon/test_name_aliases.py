from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import SHARED
from jarvis.lexicon.curation_state import ALIAS_STATES
from jarvis.lexicon.name_aliases import NameAliases
from jarvis.memory.person_store import OWNER

PRESET = ["Jervis", "Narvis", "Garvis", "Darvis", "Charvis"]


async def test_preset_aliases_become_active_aliases_of_the_name(store, lexicon_config, ordinary):
    guard = AliasGuard(lexicon_config, ordinary, "Jarvis")
    lines = await NameAliases(store, guard, "Jarvis").plant(PRESET)
    assert lines == [f"{alias}: added" for alias in PRESET]
    [term] = await store.lexicon.terms(SHARED, ["active"])
    assert (term.term, term.kind, term.source) == ("Jarvis", "name", "seed")
    aliases = await store.lexicon.aliases(OWNER, ALIAS_STATES)
    assert sorted(a.alias for a in aliases) == sorted(PRESET)
    assert {(a.term_id, a.state, a.confidence) for a in aliases} == {(term.term_id, "active", 1.0)}


async def test_a_second_plant_keeps_every_row(store, lexicon_config, ordinary):
    aliases = NameAliases(store, AliasGuard(lexicon_config, ordinary, "Jarvis"), "Jarvis")
    await aliases.plant(PRESET)
    before = await store.lexicon.aliases(OWNER, ALIAS_STATES)
    assert await aliases.plant(PRESET) == [f"{alias}: kept" for alias in PRESET]
    assert await store.lexicon.aliases(OWNER, ALIAS_STATES) == before
    assert len(await store.lexicon.terms(SHARED, ["active"])) == 1


async def test_the_guard_refuses_a_far_span(store, lexicon_config, ordinary):
    guard = AliasGuard(lexicon_config, ordinary, "Jarvis")
    [line] = await NameAliases(store, guard, "Jarvis").plant(["Bartholomew"])
    assert line.startswith("Bartholomew: refused, ")
    assert await store.lexicon.aliases(OWNER, ALIAS_STATES) == []
