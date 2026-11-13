from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.contracts import Person
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.wiki import WikiReader
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner as named_owner
from tests.lexicon.samples import alias, answer, decision, final, page, reply, seed, term, voice


@pytest.fixture
def lexicon(
    store: MemoryStore,
    reader: WikiReader,
    gateway: FakeClaudeGateway,
    prompts: PromptLibrary,
    config: JarvisConfig,
    wiki_dir: Path,
) -> Lexicon:
    page(wiki_dir, "Wiki/wiki/sources/a.md", 'authors: ["Mukherjee, S."]\ntags: [maxmin]')
    return Lexicon(store, reader, gateway, prompts, named_owner(), config)


async def test_start_plants_the_seed_harvests_the_wiki_and_loads_the_matcher(
    lexicon: Lexicon, store: MemoryStore
):
    await lexicon.start()
    corrected = lexicon.matcher.correct(final("Hey Javis, ask Jarba about Mukherjee."))
    assert corrected.text == "Hey Jarvis, ask Jarvis about Mukherjee."
    assert [c.method for c in corrected.corrections] == ["fuzzy", "alias"]
    [mukherjee] = await store.lexicon.terms("shared", ["known"])
    assert (mukherjee.term, mukherjee.source) == ("Mukherjee", "wiki")
    [maxmin] = [t for t in await store.lexicon.terms("shared", ["active"]) if t.term == "maxmin"]
    assert maxmin.source == "seed"


@pytest.mark.parametrize(
    ("owner", "names"),
    [("Denis", ["Denis"]), ("Jordan Moreau", ["Jordan", "Jordan Moreau", "Moreau"])],
)
async def test_start_plants_the_owner_name_as_an_owner_typed_term(
    store: MemoryStore,
    reader: WikiReader,
    gateway: FakeClaudeGateway,
    prompts: PromptLibrary,
    config: JarvisConfig,
    owner: str,
    names: list[str],
):
    lexicon = Lexicon(store, reader, gateway, prompts, named_owner(owner), config)
    await lexicon.start()
    await lexicon.start()
    planted = [t for t in await store.lexicon.terms("shared", ["active"]) if t.source != "seed"]
    assert [(t.term, t.source, t.kind) for t in planted] == [
        (name, "owner_typed", "name") for name in names
    ]
    spellings = [t.term for t in await store.lexicon.terms("shared", ["known", "active"])]
    assert ("Denis" in spellings) == (owner == "Denis")
    heard = final(f"This is {owner.replace('i', 'y', 1)}.")
    assert lexicon.matcher.correct(heard).text == f"This is {owner}."


async def test_start_plants_no_owner_term_while_the_name_is_unknown(
    store: MemoryStore,
    reader: WikiReader,
    gateway: FakeClaudeGateway,
    prompts: PromptLibrary,
    config: JarvisConfig,
):
    lexicon = Lexicon(store, reader, gateway, prompts, named_owner(None), config)
    await lexicon.start()
    terms = await store.lexicon.terms("shared", ["active"])
    assert [t for t in terms if t.source == "owner_typed"] == []
    assert lexicon.terms_line(100).startswith("Names and terms the owner uses: ")


async def test_a_fresh_install_knows_the_assistant_name(lexicon: Lexicon, store: MemoryStore):
    await lexicon.start()
    assert lexicon.matcher.correct(final("Jervis")).text == "Jarvis"
    assert lexicon.matcher.correct(final("Jarvik")).text == "Jarvik"
    blocked = await store.lexicon.aliases("owner", ["blocked"])
    assert {entry.alias for entry in blocked} == {"Jarvik", "Jarvison"}


async def test_a_second_start_keeps_one_row_per_entry_and_skips_the_harvest(
    lexicon: Lexicon, store: MemoryStore, wiki_dir: Path
):
    await lexicon.start()
    terms = await store.lexicon.terms("shared", ["known", "active"])
    aliases = await store.lexicon.aliases("owner", ["active"])
    page(wiki_dir, "Wiki/wiki/sources/b.md", 'authors: ["Ghirardato, P."]')
    await lexicon.start()
    assert await store.lexicon.terms("shared", ["known", "active"]) == terms
    assert await store.lexicon.aliases("owner", ["active"]) == aliases


async def test_a_stored_seed_spelling_turns_active_with_source_seed(
    lexicon: Lexicon, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Gilboa", "known", source="wiki"))
    await lexicon.start()
    [gilboa] = [t for t in await store.lexicon.terms("shared", ["active"]) if t.term == "Gilboa"]
    assert (gilboa.term_id, gilboa.source) == ("L-Gilboa", "seed")


async def test_correct_now_adds_an_active_alias_and_reloads(lexicon: Lexicon, store: MemoryStore):
    await lexicon.start()
    line = await lexicon.correct_now("Zorblick", "Zorbleck", None)
    assert line == (
        "Saved: Zorblick now reads as Zorbleck. "
        "You already said so; the reply ends here unless more was asked."
    )
    corrected = lexicon.matcher.correct(final("Ask Zorblick."))
    assert corrected.text == "Ask Zorbleck."
    terms = await store.lexicon.terms("shared", ["active"])
    [zorbleck] = [t for t in terms if t.term == "Zorbleck"]
    assert zorbleck.source == "correction"
    aliases = await store.lexicon.aliases("owner", ["active"])
    [learned] = [a for a in aliases if a.alias == "Zorblick"]
    assert (learned.confidence, learned.evidence[0]["signal"]) == (0.9, "owner_corrected")


async def test_correct_now_keeps_a_guarded_span_as_heard(lexicon: Lexicon, store: MemoryStore):
    await lexicon.start()
    line = await lexicon.correct_now("nation", "Knightian", None)
    assert line == "Knightian is saved; nation stays as heard, being an ordinary word."
    aliases = await store.lexicon.aliases("owner", ["candidate", "active"])
    assert "nation" not in [a.alias for a in aliases]


async def test_correct_now_with_a_term_as_heard_records_an_undo(
    lexicon: Lexicon, store: MemoryStore
):
    await lexicon.start()
    line = await lexicon.correct_now("Jarvis", "Jervis", None)
    assert line == (
        "Noted: Jervis stays as heard. "
        "You already said so; the reply ends here unless more was asked."
    )
    [undone] = await store.lexicon.aliases("owner", ["candidate"])
    assert (undone.alias, undone.undone) == ("Jervis", 1)
    await lexicon.correct_now("Jarvis", "Jervis", None)
    heard = final("as Jervis, so my personal assistant")
    assert lexicon.matcher.correct(heard) == heard


async def test_curate_reloads_the_matcher(
    lexicon: Lexicon, store: MemoryStore, gateway: FakeClaudeGateway
):
    await lexicon.start()
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Javas, are you there?"),
            answer("T-2", "C-1", 102.0, "I am."),
        ],
    )
    gateway.script("sleep_light", reply([decision("T-1", "Javas", "Jarvis", "owner_corrected")]))
    await lexicon.curate()
    [correction] = lexicon.matcher.correct(final("Thanks Javas.")).corrections
    assert correction.method == "alias"


async def test_terms_line_lists_the_most_heard_terms_within_the_budget(
    lexicon: Lexicon, store: MemoryStore
):
    await lexicon.start()
    [jarvis] = [t for t in await store.lexicon.terms("shared", ["active"]) if t.term == "Jarvis"]
    await store.lexicon.upsert_term(jarvis.model_copy(update={"hits": 5}))
    await lexicon.harvest()
    line = lexicon.terms_line(12)
    assert line.startswith("Names and terms Denis uses: Jarvis, ")
    assert len(line) <= 48
    assert lexicon.terms_line(1) == ""


async def test_a_guests_alias_corrects_only_while_the_guest_is_present(
    lexicon: Lexicon, store: MemoryStore
):
    guest = Person(person_id="PN-G", name=None, guest_number=1, created_ts=1.0, last_spoken_ts=None)
    await store.persons.add(guest)
    await lexicon.start()
    await store.lexicon.upsert_term(term("Zorbleck"))
    await store.lexicon.upsert_alias(
        alias("Karlo", "L-Zorbleck", "active", person_id="PN-G", alias_id="AL-guest")
    )
    await lexicon.set_present([])
    assert lexicon.matcher.correct(final("Ask Karlo.")).text == "Ask Karlo."
    await lexicon.set_present([guest])
    assert lexicon.matcher.correct(final("Ask Karlo.")).text == "Ask Zorbleck."
    await lexicon.set_present([])
    assert lexicon.matcher.correct(final("Ask Karlo.")).text == "Ask Karlo."
    assert lexicon.name_matcher.correct(final("Ask Karlo.")).text == "Ask Zorbleck."


async def test_start_moves_the_owners_terms_to_shared_and_keeps_the_owners_aliases(
    lexicon: Lexicon, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Gilboa", person_id="owner"))
    await store.lexicon.upsert_alias(alias("Jilbo", "L-Gilboa", "active"))
    await lexicon.start()
    assert await store.lexicon.terms("owner", ["known", "active", "retired"]) == []
    [gilboa] = [t for t in await store.lexicon.terms("shared", ["active"]) if t.term == "Gilboa"]
    assert (gilboa.term_id, gilboa.person_id) == ("L-Gilboa", "shared")
    [jilbo] = [a for a in await store.lexicon.aliases("owner", ["active"]) if a.alias == "Jilbo"]
    assert (jilbo.alias, jilbo.term_id) == ("Jilbo", "L-Gilboa")
    before = await store.lexicon.terms("shared", ["known", "active", "retired"])
    await lexicon.start()
    assert await store.lexicon.terms("shared", ["known", "active", "retired"]) == before
    assert lexicon.matcher.correct(final("Ask Jilbo.")).text == "Ask Gilboa."
