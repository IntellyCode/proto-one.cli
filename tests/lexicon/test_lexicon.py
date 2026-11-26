import pytest

from jarvis.config import JarvisConfig
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from tests.fakes.owner import owner as named_owner
from tests.lexicon.samples import final, term


@pytest.fixture
def lexicon(store: MemoryStore, config: JarvisConfig) -> Lexicon:
    return Lexicon(store, named_owner(), config)


async def test_start_plants_the_seed_and_loads_the_matcher(lexicon: Lexicon, store: MemoryStore):
    await lexicon.start()
    corrected = lexicon.matcher.correct(final("Hey Javis, ask Jarba about maxmin."))
    assert corrected.text == "Hey Jarvis, ask Jarvis about maxmin."
    assert [c.method for c in corrected.corrections] == ["fuzzy", "alias"]
    [maxmin] = [t for t in await store.lexicon.terms("shared", ["active"]) if t.term == "maxmin"]
    assert maxmin.source == "seed"


@pytest.mark.parametrize(
    ("owner", "names"),
    [("Alex", ["Alex"]), ("Jordan Moreau", ["Jordan", "Jordan Moreau", "Moreau"])],
)
async def test_start_plants_the_owner_name_as_an_owner_typed_term(
    store: MemoryStore, config: JarvisConfig, owner: str, names: list[str]
):
    lexicon = Lexicon(store, named_owner(owner), config)
    await lexicon.start()
    await lexicon.start()
    planted = [t for t in await store.lexicon.terms("shared", ["active"]) if t.source != "seed"]
    assert [(t.term, t.source, t.kind) for t in planted] == [
        (name, "owner_typed", "name") for name in names
    ]
    heard = final(f"This is {owner.replace('i', 'y', 1)}.")
    assert lexicon.matcher.correct(heard).text == f"This is {owner}."


async def test_the_seed_blocks_its_blocked_spellings(lexicon: Lexicon):
    await lexicon.start()
    assert lexicon.matcher.correct(final("Jervis")).text == "Jarvis"
    assert lexicon.matcher.correct(final("Jarvik")).text == "Jarvik"


async def test_a_second_start_keeps_one_row_per_term(lexicon: Lexicon, store: MemoryStore):
    await lexicon.start()
    terms = await store.lexicon.terms("shared", ["known", "active"])
    await lexicon.start()
    assert await store.lexicon.terms("shared", ["known", "active"]) == terms


async def test_a_stored_term_keeps_its_id_and_corrects(lexicon: Lexicon, store: MemoryStore):
    await store.lexicon.upsert_term(
        term("Ghirardato", term_id="L-9", state="active", source="wiki").model_copy(
            update={"person_id": "shared"}
        )
    )
    await lexicon.start()
    corrected = lexicon.matcher.correct(final("ask Ghirardatto"))
    assert corrected.text == "ask Ghirardato"
    assert [c.term_id for c in corrected.corrections] == ["L-9"]


async def test_correct_now_teaches_a_term_and_an_alias_the_matcher_applies(
    lexicon: Lexicon, store: MemoryStore
):
    await lexicon.start()
    line = await lexicon.correct_now("nigh tian", "Zorbian")
    assert line.startswith("Saved: nigh tian now reads as Zorbian.")
    terms = await store.lexicon.terms("shared", ["active"])
    [knightian] = [t for t in terms if t.term == "Zorbian"]
    assert knightian.source == "correction"
    assert lexicon.matcher.correct(final("a nigh tian risk")).text == "a Zorbian risk"
    assert lexicon.matcher.correct(final("Hey Javis")).text == "Hey Jarvis"
    await lexicon.correct_now("nigh tian", "Zorbian")
    assert len(await store.lexicon.aliases("owner", ["active"])) == 1


async def test_correct_now_keeps_a_single_ordinary_word_as_heard(lexicon: Lexicon):
    await lexicon.start()
    assert (await lexicon.correct_now("the", "Zorbian")).startswith(
        "the is an ordinary word; it stays as heard."
    )
    assert lexicon.matcher.correct(final("the risk")).text == "the risk"
