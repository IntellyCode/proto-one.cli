import time

import numpy as np
import pytest

from jarvis.config.memory_config import MemoryConfig
from jarvis.memory.database import Database
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.retriever import Retriever
from jarvis.memory.turn_log import TurnLog
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import add, op, turn


@pytest.fixture
def retriever(
    database: Database,
    embedder: FakeEmbedder,
    repository: MemoryRepository,
    memory_config: MemoryConfig,
) -> Retriever:
    return Retriever(database, embedder, repository, memory_config)


async def age(database: Database, memory_id: str, days: float):
    then = time.time() - days * 86_400
    await database.run(
        lambda connection: connection.execute(
            "UPDATE memories SET created_ts = ?, last_accessed_ts = ? WHERE id = ?",
            (then, then, memory_id),
        )
    )


async def test_relevant_memory_ranks_above_irrelevant(
    retriever: Retriever, repository: MemoryRepository
):
    relevant, irrelevant = await repository.apply(
        [
            add("fact", "Denis prefers green tea in the morning"),
            add("fact", "the bus leaves at six"),
        ],
        "sleep_agent",
        "S-1",
    )
    items = await retriever.recall("green tea morning", None, 8, 900)
    assert [item.ref for item in items][:2] == [relevant, irrelevant]
    assert items[0].score > items[1].score


async def test_fresh_memory_ranks_above_the_same_text_30_days_old(
    retriever: Retriever, repository: MemoryRepository, database: Database
):
    old, fresh = await repository.apply(
        [add("fact", "Denis prefers green tea"), add("fact", "Denis prefers green tea")],
        "sleep_agent",
        "S-1",
    )
    await age(database, old, 30)
    assert [item.ref for item in await retriever.recall("green tea", None, 8, 900)] == [fresh, old]


async def test_recall_touches_returned_memories(
    retriever: Retriever, repository: MemoryRepository
):
    [memory_id] = await repository.apply([add("fact", "green tea")], "sleep_agent", "S-1")
    await retriever.recall("green tea", None, 8, 900)
    await retriever.recall("green tea", None, 8, 900)
    [memory] = await repository.get([memory_id])
    assert (memory.strength, memory.access_count) == (4.0, 2)


async def test_recall_stops_at_the_token_budget(
    retriever: Retriever, repository: MemoryRepository
):
    texts = [f"green tea note {word} ".ljust(40, "x") for word in ("one", "two", "three")]
    await repository.apply([add("fact", text) for text in texts], "sleep_agent", "S-1")
    assert len(await retriever.recall("green tea note", None, 8, 20)) == 2
    assert len(await retriever.recall("green tea note", None, 8, 19)) == 1
    assert len(await retriever.recall("green tea note", None, 1, 900)) == 1


async def test_recall_excludes_turns_of_the_given_conversation(
    retriever: Retriever, database: Database, embedder: FakeEmbedder, conversations
):
    turns = TurnLog(database, embedder)
    await turns.append(turn("T-1", "C-1", 1_000.0, "green tea talk"))
    await turns.append(turn("T-2", "C-2", 2_000.0, "green tea talk"))
    items = await retriever.recall("green tea", "C-1", 8, 900)
    assert [(item.ref, item.source, item.kind) for item in items] == [("T-2", "turn", "turn")]


async def test_recall_deep_includes_archived_and_newest_of_each_chain(
    retriever: Retriever, repository: MemoryRepository, database: Database
):
    archived, superseded = await repository.apply(
        [add("episode", "green tea tasting day"), add("fact", "green tea is the favourite")],
        "sleep_agent",
        "S-1",
    )
    await repository.apply([op("archive", "episode", archived)], "sleep_agent", "S-2")
    [newest] = await repository.apply(
        [op("update", "fact", superseded, text="green tea and matcha are the favourites")],
        "sleep_agent",
        "S-3",
    )
    assert [item.ref for item in await retriever.recall("green tea", None, 8, 900)] == [newest]
    deep = {item.ref for item in await retriever.recall_deep("green tea", None, None)}
    assert deep == {archived, newest}


async def test_recall_deep_bounds_creation_time(
    retriever: Retriever, repository: MemoryRepository, database: Database
):
    old, fresh = await repository.apply(
        [add("fact", "green tea one"), add("fact", "green tea two")], "sleep_agent", "S-1"
    )
    await age(database, old, 10)
    since = time.time() - 86_400
    assert [item.ref for item in await retriever.recall_deep("green tea", since, None)] == [fresh]
    assert [item.ref for item in await retriever.recall_deep("green tea", None, since)] == [old]


class ScriptedEmbedder(FakeEmbedder):
    """`FakeEmbedder` whose every query embeds to the first basis vector."""

    async def query(self, text: str) -> np.ndarray:
        """Returns the first basis vector."""
        return basis(1.0)


def basis(cosine: float) -> np.ndarray:
    vector = np.zeros(768, dtype=np.float32)
    vector[0], vector[1] = cosine, np.sqrt(1 - cosine**2)
    return vector


@pytest.fixture
def scripted(
    database: Database, repository: MemoryRepository, memory_config: MemoryConfig
) -> Retriever:
    return Retriever(database, ScriptedEmbedder(), repository, memory_config)


async def gists(
    repository: MemoryRepository, *specs: tuple[float, str], **attrs
) -> list[str]:
    ops = [
        add("gist", f"gist {n} about ambiguity", attrs={"page": page, **attrs})
        for n, (_, page) in enumerate(specs)
    ]
    vectors = np.stack([basis(cosine) for cosine, _ in specs])
    return await repository.apply(ops, "sleep_agent", "S-1", vectors)


async def test_recall_leaves_out_gists_and_keeps_notes_within_their_conversation(
    retriever: Retriever, repository: MemoryRepository
):
    gist, fact = await repository.apply(
        [add("gist", "green tea gist", attrs={"page": "a.md"}), add("fact", "green tea fact")],
        "sleep_agent",
        "S-1",
    )
    [note] = await repository.apply(
        [add("note", "remember the green tea", attrs={"conversation_id": "C-1"})],
        "responder",
        "S-2",
    )
    assert {item.ref for item in await retriever.recall("green tea", "C-1", 8, 900)} == {
        note,
        fact,
    }
    assert {item.ref for item in await retriever.recall("green tea", "C-2", 8, 900)} == {fact}
    assert {item.ref for item in await retriever.recall("green tea", None, 8, 900)} == {fact}
    deep = {item.ref for item in await retriever.recall_deep("green tea", None, None)}
    assert deep == {gist, fact}


async def test_related_fuses_cosine_and_bm25_over_the_kinds_asked_and_touches_nothing(
    retriever: Retriever, repository: MemoryRepository
):
    gist, fact, bus, archived = await repository.apply(
        [
            add("gist", "Varga and Moreau study overconcentration", attrs={"page": "a.md"}),
            add("fact", "Moreau presents the Varga and Moreau paper in Vienna"),
            add("fact", "the bus leaves at six"),
            add("fact", "Moreau wrote the Varga and Moreau paper"),
        ],
        "sleep_agent",
        "S-1",
    )
    await repository.apply([op("archive", "fact", archived)], "sleep_agent", "S-2")
    await repository.apply([add("lesson", "the Varga and Moreau paper")], "lessons", "S-3")
    related = await retriever.related("the Varga and Moreau paper", ["gist", "fact"], 3)
    assert [memory.id for memory in related][:2] in ([gist, fact], [fact, gist])
    assert {memory.kind for memory in related} == {"gist", "fact"}
    assert archived not in {memory.id for memory in related}
    assert [memory.id for memory in await retriever.related("Varga", ["fact"], 1)] == [fact]
    assert all(memory.access_count == 0 for memory in await repository.get([gist, fact, bus]))


async def test_gist_slot_admits_at_085_and_refuses_at_060(
    scripted: Retriever, repository: MemoryRepository
):
    admitted, _ = await gists(repository, (0.85, "a.md"), (0.60, "b.md"))
    [item] = await scripted.gists("what is ambiguity")
    assert (item.ref, item.kind) == (admitted, "gist")
    assert item.score == pytest.approx(0.85, abs=0.001)


async def test_second_gist_comes_from_another_page_within_the_margin(
    scripted: Retriever, repository: MemoryRepository
):
    first, close, _ = await gists(repository, (0.85, "a.md"), (0.82, "b.md"), (0.81, "c.md"))
    assert [item.ref for item in await scripted.gists("ambiguity")] == [first, close]
    first, far = await gists(repository, (0.95, "d.md"), (0.89, "e.md"))
    assert [item.ref for item in await scripted.gists("ambiguity")] == [first]


async def test_second_gist_of_the_same_page_is_dropped(
    scripted: Retriever, repository: MemoryRepository
):
    first, _, other = await gists(repository, (0.85, "a.md"), (0.84, "a.md"), (0.83, "b.md"))
    assert [item.ref for item in await scripted.gists("ambiguity")] == [first, other]


async def test_author_or_year_in_the_query_adds_005(
    scripted: Retriever, repository: MemoryRepository
):
    [named] = await gists(repository, (0.80, "a.md"), authors=["Knight, F."], year=1921)
    [plain] = await scripted.gists("what is ambiguity")
    [by_author] = await scripted.gists("what did Knight say about ambiguity")
    [by_year] = await scripted.gists("the 1921 book on ambiguity")
    assert by_author.ref == by_year.ref == named
    assert by_author.score - plain.score == pytest.approx(0.05, abs=0.001)
    assert by_year.score - plain.score == pytest.approx(0.05, abs=0.001)


async def test_gists_are_touched_and_fit_the_token_budget(
    scripted: Retriever, repository: MemoryRepository
):
    ops = [
        add("gist", f"gist {word} " + "word " * 300, attrs={"page": f"{word}.md"})
        for word in ("one", "two")
    ]
    one, _ = await repository.apply(
        ops, "sleep_agent", "S-1", np.stack([basis(0.85), basis(0.84)])
    )
    assert [item.ref for item in await scripted.gists("gist")] == [one]
    [memory] = await repository.get([one])
    assert memory.access_count == 1


async def test_recall_accepts_fts_syntax_characters_in_queries(
    retriever: Retriever, repository: MemoryRepository
):
    await repository.apply([add("fact", "green tea")], "sleep_agent", "S-1")
    assert len(await retriever.recall('what\'s "green" tea? (NEAR) -AND*', None, 8, 900)) == 1
