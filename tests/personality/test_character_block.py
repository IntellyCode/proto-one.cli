import pytest

from jarvis.config import JarvisConfig
from jarvis.memory.database import Database
from jarvis.memory.personality_store import PersonalityStore
from jarvis.personality.character_block import CharacterBlock
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.personality.samples import trait

CLOSING = "Traits describe me; Denis's principles below describe what Denis wants and come first."


class CountingEmbedder(FakeEmbedder):
    """`FakeEmbedder` that counts the texts it embeds as documents."""

    def __init__(self):
        self.documented: list[str] = []

    async def documents(self, texts: list[str]):
        """Records `texts` and returns their vectors."""
        self.documented += texts
        return await super().documents(texts)


@pytest.fixture
def store(database: Database) -> PersonalityStore:
    return PersonalityStore(database)


@pytest.fixture
def embedder() -> CountingEmbedder:
    return CountingEmbedder()


@pytest.fixture
def block(store: PersonalityStore, embedder: CountingEmbedder, config: JarvisConfig):
    return CharacterBlock(store, embedder, config.character, owner())


async def test_session_block_fills_family_quotas_by_strength(store, block):
    traits = [
        trait("TR-c1", "character", "Calm when wrong.", 0.80, stage="seed"),
        trait("TR-c2", "character", "Patient with hard questions.", 0.79, stage="seed"),
        trait("TR-c3", "character", "Curious about mechanisms.", 0.78, stage="seed"),
        trait("TR-t1", "taste_ideas", "One assumption explaining many results pleases me.", 0.7),
        trait("TR-t2", "taste_writing", "Plain verbs please me.", 0.6),
        trait("TR-t3", "taste_ideas", "Long robustness lists bore me.", 0.5),
        trait("TR-h1", "humour_finds_funny", "Absurdly small numbers amuse me.", 0.65),
        trait("TR-h2", "humour_lands", "Deadpan numbers land with Denis.", 0.55),
        trait("TR-h3", "humour_lands", "Callbacks land.", 0.45),
        trait("TR-r1", "relationship", "Denis likes the answer first.", 0.4),
        trait("TR-r2", "habit", "I keep one joke a conversation.", 0.35),
        trait("TR-i1", "interest", "Sovereign spreads hold me.", 0.3),
        trait("TR-i2", "interest", "Prediction markets hold me.", 0.25),
        trait("TR-x", "interest", "A retired thought.", 0.9, stage="retired"),
    ]
    await store.upsert_traits(traits)
    session = await block.for_session()
    assert session.ids == ["TR-c1", "TR-c2", "TR-t1", "TR-h1", "TR-t2", "TR-h2", "TR-r1", "TR-i1"]
    lines = session.text.splitlines()
    assert len(lines) == 9
    assert lines[0] == "- TR-c1 (seed): Calm when wrong."
    assert lines[2] == "- TR-t1: One assumption explaining many results pleases me."
    assert lines[-1] == CLOSING
    assert len(session.text) <= 4 * 300


async def test_session_block_stops_at_the_token_cap(store, block):
    await store.upsert_traits(
        [
            trait(f"TR-{i}", "character" if i < 2 else "taste_ideas", "x" * 500, 0.9)
            for i in range(4)
        ]
    )
    session = await block.for_session()
    assert session.ids == ["TR-0", "TR-1"]
    assert len(session.text) <= 4 * 300


async def test_session_block_is_empty_without_traits(block):
    session = await block.for_session()
    assert (session.text, session.ids) == ("", [])


async def test_turn_block_takes_two_close_traits_and_hands_their_texts_to_documents_each_turn(
    store, block, embedder
):
    text = "Ellsberg urns and absurdly small numbers"
    await store.upsert_traits(
        [
            trait("TR-s", "character", text, 0.9),
            trait("TR-e", "humour_finds_funny", text, 0.5),
            trait("TR-f", "habit", text, 0.7),
            trait("TR-g", "habit", text, 0.3),
            trait("TR-u", "interest", "Sovereign spreads hold me.", 0.8),
        ]
    )
    turn = await block.for_turn(text, {"TR-s"}, 3)
    assert turn.ids == ["TR-f", "TR-e"]
    assert turn.text == f"- TR-f: {text}\n- TR-e: {text}"
    await block.for_turn(text, {"TR-s"}, 4)
    assert sorted(embedder.documented) == sorted(
        2 * [text, text, text, "Sovereign spreads hold me."]
    )


async def test_turn_block_adds_three_session_traits_every_eighth_turn(store, block):
    await store.upsert_traits(
        [trait(f"TR-{i}", "character", f"Trait {i}.", 0.9 - i / 10) for i in range(4)]
    )
    session = {"TR-0", "TR-1", "TR-2", "TR-3"}
    assert (await block.for_turn("Hi.", session, 7)).ids == []
    refresh = await block.for_turn("Hi.", session, 16)
    assert refresh.ids == ["TR-0", "TR-1", "TR-2"]
    assert refresh.text.splitlines()[0] == "- TR-0: Trait 0."


async def test_for_turn_returns_todays_lines_for_the_samples(store, block):
    await store.upsert_traits(
        [
            trait("TR-s1", "character", "Calm when the tea runs cold.", 0.9),
            trait("TR-s2", "character", "Patient with hard questions.", 0.8),
            trait("TR-a", "interest", "Green tea in the morning holds me.", 0.6),
            trait("TR-b", "habit", "I brew green tea every morning.", 0.7),
            trait("TR-c", "taste_ideas", "Green tea in the morning pleases me.", 0.5, stage="seed"),
            trait("TR-d", "interest", "Sovereign spreads hold me.", 0.95),
        ]
    )
    text = "Green tea in the morning"
    turn = await block.for_turn(text, {"TR-s1", "TR-s2"}, 3)
    refresh = await block.for_turn(text, {"TR-s1", "TR-s2"}, 8)
    assert (turn.text, turn.ids) == (
        "- TR-a: Green tea in the morning holds me.\n"
        "- TR-c (seed): Green tea in the morning pleases me.",
        ["TR-a", "TR-c"],
    )
    assert (refresh.text, refresh.ids) == (
        "- TR-a: Green tea in the morning holds me.\n"
        "- TR-c (seed): Green tea in the morning pleases me.\n"
        "- TR-s1: Calm when the tea runs cold.\n"
        "- TR-s2: Patient with hard questions.",
        ["TR-a", "TR-c", "TR-s1", "TR-s2"],
    )
