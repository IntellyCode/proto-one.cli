import datetime

from jarvis.contracts import ExchangeSummary
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.time_sense import TimeSense
from jarvis.transcript.conversation_reader import PAGE_CHARS, PAGE_CUT, ConversationReader
from tests.fakes.owner import owner
from tests.memory.samples import turn


def at(*parts: int) -> float:
    return datetime.datetime(*parts).timestamp()


def local(ts: float, fmt: str = "%Y-%m-%d %H:%M") -> str:
    return datetime.datetime.fromtimestamp(ts).strftime(fmt)


def reader(database, time_sense: TimeSense) -> ConversationReader:
    return ConversationReader(
        TurnLog(database), ExchangeLog(database), time_sense, owner(), "Jarvis"
    )


async def test_read_returns_the_turns_in_order_with_their_summaries_before_the_next_turn(
    database, conversations, time_sense
):
    turns, exchanges = TurnLog(database), ExchangeLog(database)
    await turns.append(turn("T-1", "C-1", at(2026, 12, 28, 9), "Draft it.", speaker="user"))
    await turns.append(turn("T-2", "C-1", at(2026, 12, 28, 9, 5), "Done.", speaker="assistant"))
    await exchanges.append(
        ExchangeSummary(
            ref="T-2",
            conversation_id="C-1",
            ts=at(2026, 12, 28, 9, 4),
            summary="searched the mail",
        )
    )
    page = await reader(database, time_sense).read("2026-12-28 08:00")
    assert page.split("\n") == [
        "[2026-12-28 09:00] Alex: Draft it.",
        "[2026-12-28 09:04] (Jarvis's tools: searched the mail)",
        "[2026-12-28 09:05] Jarvis [reply]: Done.",
        "End of the record in this range.",
    ]


async def test_read_leaves_out_the_off_the_record_turns_and_their_summaries(
    database, conversations, time_sense
):
    turns, exchanges = TurnLog(database), ExchangeLog(database)
    await turns.append(turn("T-1", "C-1", at(2026, 12, 28, 9), "keep this", speaker="user"))
    await turns.append(
        turn("T-2", "C-1", at(2026, 12, 28, 9, 1), "between us", speaker="user", off_record=True)
    )
    await exchanges.append(
        ExchangeSummary(ref="T-2", conversation_id="C-1", ts=at(2026, 12, 28, 9, 1), summary="x")
    )
    page = await reader(database, time_sense).read("2026-12-28")
    assert "between us" not in page and "(Jarvis's tools" not in page
    assert "keep this" in page


async def test_read_pages_whole_turns_and_ends_with_the_time_where_it_goes_on(
    database, conversations, time_sense
):
    turns = TurnLog(database)
    starts = [at(2026, 12, 28, 9), at(2026, 12, 28, 9, 1), at(2026, 12, 28, 9, 2)]
    for index, start in enumerate(starts):
        await turns.append(turn(f"T-{index}", "C-1", start, "w" * 15_000, speaker="user"))
    rows = reader(database, time_sense)
    first = await rows.read("2026-12-28")
    assert first.count("Alex: ") == 2
    goes_on = local(starts[2], "%Y-%m-%d %H:%M:%S.%f")
    assert first.endswith(f"Goes on at {goes_on}.")
    second = await rows.read(goes_on)
    assert second.count("Alex: ") == 1
    assert second.endswith("End of the record in this range.")


async def test_a_date_alone_as_end_stands_for_the_whole_day(database, conversations, time_sense):
    turns = TurnLog(database)
    await turns.append(turn("T-1", "C-1", at(2026, 12, 28, 23), "last of the day", speaker="user"))
    await turns.append(turn("T-2", "C-1", at(2026, 12, 29, 1), "next day", speaker="user"))
    page = await reader(database, time_sense).read("2026-12-28", "2026-12-28")
    assert "last of the day" in page and "next day" not in page
    assert "next day" not in await reader(database, time_sense).read("2026-12-28", "2026-12-28")


async def test_search_matches_turns_and_summaries_newest_first_with_dated_lines(
    database, conversations, time_sense
):
    turns, exchanges = TurnLog(database), ExchangeLog(database)
    await turns.append(turn("T-1", "C-1", at(2026, 12, 28, 9), "The Mouser quote", speaker="user"))
    await turns.append(turn("T-2", "C-1", at(2026, 12, 28, 10), "Mouser again", speaker="user"))
    await exchanges.append(
        ExchangeSummary(
            ref="T-1",
            conversation_id="C-1",
            ts=at(2026, 12, 28, 9, 30),
            summary="read the mouser invoice",
        )
    )
    page = await reader(database, time_sense).search("MOUSER invoice")
    assert page == "[2026-12-28 09:30] (Jarvis's tools: read the mouser invoice)\n1 matches."
    page = await reader(database, time_sense).search("mouser")
    assert page.split("\n") == [
        "[2026-12-28 10:00] Alex: Mouser again",
        "[2026-12-28 09:30] (Jarvis's tools: read the mouser invoice)",
        "[2026-12-28 09:00] Alex: The Mouser quote",
        "3 matches.",
    ]


async def test_search_counts_the_matches_that_do_not_fit_one_page(
    database, conversations, time_sense
):
    turns = TurnLog(database)
    for index in range(3):
        start = at(2026, 12, 28, 9, index)
        await turns.append(turn(f"T-{index}", "C-1", start, "invoice " * 3000, speaker="user"))
    page = await reader(database, time_sense).search("invoice")
    last_shown = local(at(2026, 12, 28, 9, 2), "%Y-%m-%d %H:%M:%S")
    assert page.endswith(f"2 more matches before {last_shown}.")


async def test_search_without_a_match_says_so(database, conversations, time_sense):
    assert await reader(database, time_sense).search("nothing") == "No matches."


async def walk(reader: ConversationReader, start: str, owner_only: bool = False) -> list[str]:
    """Returns every page of the record from `start`, each read at the time the one before ends."""
    pages = []
    while True:
        page = await reader.read(start, owner_only=owner_only)
        pages.append(page)
        last = page.splitlines()[-1]
        if not last.startswith("Goes on at "):
            return pages
        start = last[len("Goes on at ") : -1]


async def test_a_dense_span_of_summaries_keeps_each_page_within_the_page_size(
    database, conversations, time_sense
):
    turns, exchanges = TurnLog(database), ExchangeLog(database)
    await turns.append(turn("T-1", "C-1", at(2026, 12, 28, 9), "first", speaker="user"))
    for index in range(60):
        ts = at(2026, 12, 28, 9, 0) + 1 + index * 0.5
        await exchanges.append(
            ExchangeSummary(
                ref="T-1",
                conversation_id="C-1",
                ts=ts,
                summary=f"tool{index:02d} " + "s" * 1_000,
            )
        )
    await turns.append(turn("T-2", "C-1", at(2026, 12, 28, 10), "last", speaker="user"))
    pages = await walk(reader(database, time_sense), "2026-12-28")
    assert all(len(page) <= PAGE_CHARS for page in pages)
    text = "\n".join(pages)
    assert len(pages) > 1
    assert all(text.count(f"tool{index:02d}") == 1 for index in range(60))
    assert text.count("Alex: last") == 1 and text.count("Alex: first") == 1


async def test_an_oversized_row_is_cut_with_a_mark_and_reading_goes_on(
    database, conversations, time_sense
):
    turns = TurnLog(database)
    await turns.append(
        turn("T-1", "C-1", at(2026, 12, 28, 9), "w" * (PAGE_CHARS * 2), speaker="user")
    )
    await turns.append(turn("T-2", "C-1", at(2026, 12, 28, 9, 5), "after it", speaker="user"))
    rows = reader(database, time_sense)
    pages = await walk(rows, "2026-12-28")
    assert all(len(page) <= PAGE_CHARS for page in pages)
    assert pages[0].count(PAGE_CUT) == 1 and "after it" not in pages[0]
    assert sum(page.count("after it") for page in pages) == 1


async def test_two_rows_in_one_second_at_a_page_boundary_do_not_repeat(
    database, conversations, time_sense
):
    turns = TurnLog(database)
    base = at(2026, 12, 28, 9)
    await turns.append(turn("T-1", "C-1", base + 0.25, "first-row " + "a" * 25_000, speaker="user"))
    await turns.append(
        turn("T-2", "C-1", base + 0.75, "second-row " + "b" * 25_000, speaker="user")
    )
    pages = await walk(reader(database, time_sense), "2026-12-28")
    text = "\n".join(pages)
    assert len(pages) == 2
    assert text.count("first-row") == 1 and text.count("second-row") == 1


async def test_owner_only_pages_hold_his_turns_across_the_replies_between_them(
    database, conversations, time_sense
):
    turns = TurnLog(database)
    await turns.append(turn("T-1", "C-1", at(2026, 12, 1, 9), "first day", speaker="user"))
    for index in range(5):
        await turns.append(
            turn(f"R-{index}", "C-1", at(2026, 12, 10, 9, index), "r" * 15_000, speaker="assistant")
        )
    await turns.append(turn("T-2", "C-1", at(2026, 12, 20, 9), "later day", speaker="user"))
    rows = reader(database, time_sense)
    page = await rows.read("2026-12-01", owner_only=True)
    assert page.split("\n") == [
        "[2026-12-01 09:00] Alex: first day",
        "[2026-12-20 09:00] Alex: later day",
        "End of the record in this range.",
    ]
    assert len(await walk(rows, "2026-12-01")) > 1


async def test_owner_extent_counts_his_turns_from_a_time_and_the_pages_they_fill(
    database, conversations, time_sense
):
    turns = TurnLog(database)
    for index in range(3):
        start = at(2026, 12, 28, 9, index)
        await turns.append(turn(f"T-{index}", "C-1", start, "w" * 15_000, speaker="user"))
    await turns.append(turn("R-1", "C-1", at(2026, 12, 28, 9, 5), "reply", speaker="assistant"))
    rows = reader(database, time_sense)
    extent = await rows.owner_extent(0.0)
    assert extent.turns == 3
    assert extent.first == "2026-12-28 09:00" and extent.last == "2026-12-28 09:02"
    assert extent.pages == len(await walk(rows, "2026-12-28", owner_only=True)) == 2
    later = await rows.owner_extent(at(2026, 12, 28, 9, 1))
    assert later.turns == 2 and later.first == "2026-12-28 09:01"


async def test_owner_extent_of_a_span_with_no_words_of_his_is_empty(
    database, conversations, time_sense
):
    turns = TurnLog(database)
    await turns.append(turn("R-1", "C-1", at(2026, 12, 28, 9), "reply", speaker="assistant"))
    await turns.append(
        turn("T-1", "C-1", at(2026, 12, 28, 9, 1), "between us", speaker="user", off_record=True)
    )
    extent = await reader(database, time_sense).owner_extent(0.0)
    assert (extent.turns, extent.pages, extent.first, extent.last) == (0, 0, None, None)
