import time
from pathlib import Path

from jarvis.heartbeat.wiki_picker import WikiPicker
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.wiki import WikiReader
from tests.heartbeat.conftest import PAGES
from tests.heartbeat.samples import no_interest, record
from tests.memory.samples import add

HOUR = 3600.0
NO_DRAW = 0
DRAW = 1


def picker(
    reader: WikiReader,
    log: HeartbeatLog,
    kv: KvStore,
    memories: MemoryRepository,
    interest=no_interest,
    seed: int = NO_DRAW,
) -> WikiPicker:
    return WikiPicker(reader, log, kv, memories, 72, interest, 0.7, seed)


async def read_all(log: HeartbeatLog, hours_ago: dict[str, float]):
    now = time.time()
    for page in PAGES:
        await log.append(record(page, now - hours_ago.get(page, 1.0) * HOUR))


async def remember_all(wiki_picker, log: HeartbeatLog):
    while (page := await wiki_picker.next_page()) is not None:
        await wiki_picker.remember(page)
        await log.append(record(str(page), time.time() - 100 * HOUR))


async def due_gist(memories: MemoryRepository, page: str, due_ts: float):
    await memories.apply(
        [add("gist", f"gist of {page}", attrs={"page": page, "next_review_ts": due_ts})],
        "sleep_agent",
        "S-1",
    )


async def test_candidates_are_concept_and_source_pages_only(
    reader, log, kv, memories
):
    wiki_picker = picker(reader, log, kv, memories)
    picked = []
    while (page := await wiki_picker.next_page()) is not None:
        picked.append(str(page))
        await log.append(record(str(page), time.time()))
    assert picked == sorted(PAGES)


async def test_never_read_page_comes_before_changed_pages(reader, log, kv, memories):
    now = time.time()
    for page in PAGES[1:]:
        await log.append(record(page, now - 100 * HOUR))
    assert await picker(reader, log, kv, memories).next_page() == Path(PAGES[0])


async def test_least_recently_read_page_comes_first(reader, log, kv, memories):
    await read_all(log, {PAGES[0]: 80.0, PAGES[3]: 100.0, PAGES[5]: 90.0})
    assert await picker(reader, log, kv, memories).next_page() == Path(PAGES[3])


async def test_pages_read_within_72_hours_are_skipped(reader, log, kv, memories):
    await read_all(log, {PAGES[2]: 73.0})
    wiki_picker = picker(reader, log, kv, memories)
    assert await wiki_picker.next_page() == Path(PAGES[2])
    await log.append(record(PAGES[2], time.time()))
    assert await wiki_picker.next_page() is None


async def test_unchanged_page_is_skipped_until_it_changes(wiki, reader, log, kv, memories):
    await read_all(log, {PAGES[1]: 100.0})
    wiki_picker = picker(reader, log, kv, memories)
    assert await wiki_picker.next_page() == Path(PAGES[1])
    await wiki_picker.remember(Path(PAGES[1]))
    assert await wiki_picker.next_page() is None
    (wiki / PAGES[1]).write_text("# Rewritten\n")
    assert await wiki_picker.next_page() == Path(PAGES[1])


async def test_page_without_a_remembered_digest_is_picked_again(reader, log, kv, memories):
    await read_all(log, {PAGES[1]: 100.0})
    wiki_picker = picker(reader, log, kv, memories)
    assert await wiki_picker.next_page() == Path(PAGES[1])
    assert await wiki_picker.next_page() == Path(PAGES[1])


async def test_due_gist_reviews_follow_in_due_order(reader, log, kv, memories):
    wiki_picker = picker(reader, log, kv, memories)
    await remember_all(wiki_picker, log)
    now = time.time()
    await due_gist(memories, PAGES[4], now - 1 * HOUR)
    await due_gist(memories, PAGES[2], now - 2 * HOUR)
    await due_gist(memories, PAGES[0], now + 24 * HOUR)
    assert await wiki_picker.next_page() == Path(PAGES[2])


async def test_seeded_draw_takes_the_interest_page(reader, log, kv, memories):
    offered = []

    async def interest(candidates: list[str]) -> str | None:
        offered.append(candidates)
        return PAGES[4]

    assert await picker(reader, log, kv, memories, interest, DRAW).next_page() == Path(PAGES[4])
    assert offered == [sorted(PAGES)]


async def test_interest_none_falls_back_to_the_order(reader, log, kv, memories):
    offered = []

    async def interest(candidates: list[str]) -> str | None:
        offered.append(candidates)
        return None

    assert await picker(reader, log, kv, memories, interest, DRAW).next_page() == Path(PAGES[0])
    assert len(offered) == 1


async def test_excluded_pages_are_passed_over(reader, log, kv, memories):
    assert await picker(reader, log, kv, memories).next_page(
        frozenset({PAGES[0]})
    ) == Path(PAGES[1])


async def test_draw_above_the_share_skips_the_interest_page(reader, log, kv, memories):
    offered = []

    async def interest(candidates: list[str]) -> str | None:
        offered.append(candidates)
        return PAGES[4]

    assert await picker(reader, log, kv, memories, interest, NO_DRAW).next_page() == Path(PAGES[0])
    assert offered == []
