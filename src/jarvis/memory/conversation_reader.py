import datetime
import math

from pydantic import BaseModel

from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.transcript_lines import TranscriptLines
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense

PAGE_CHARS = 40_000
READ_CLOSING_CHARS = 64
SEARCH_CLOSING_CHARS = 160
FIRST_BATCH = 64
CUT_MARK = " [cut]"
START_MARGIN_S = 0.000001
MICRO_STAMP = "%Y-%m-%d %H:%M:%S.%f"
OWNER_ROW_FRAME = 22
"""The characters of an owner row besides its label and text: the stamp in brackets, the colon
and the space after the label, and the line break."""
STAMP = "%Y-%m-%d %H:%M"


class OwnerExtent(BaseModel):
    """The owner's turns from a time on: their count, the pages they fill, and when they run.

    `first` and `last` are the local times `YYYY-MM-DD HH:MM` of the first and the last turn, None
    when there are none.
    """

    turns: int
    pages: int
    first: str | None
    last: str | None


class ConversationReader:
    """Reads the conversation record by time, one page of dated text at a time.

    Off-the-record turns and their exchange summaries are left out of every page. Times are local
    `YYYY-MM-DD HH:MM`, `YYYY-MM-DD HH:MM:SS` or `YYYY-MM-DD HH:MM:SS.ffffff`, and a date alone
    stands for its whole day.

    `read(start, end)` returns the turns from `start` up to `end`, whole and in order, with the
    exchange summaries stamped before each turn placed before it. A page, its closing line
    included, holds at most `PAGE_CHARS` characters. The closing line is `Goes on at <time>.`
    with the exact start of the next unread row, which the next call takes as `start`, or
    `End of the record in this range.` when no row is left. A row longer than the page is cut at
    the page's end and ends in ` [cut]`; reading goes on after its turn.

    `read(start, end, owner_only=True)` returns the same pages holding the owner's turns alone, with
    no exchange summaries, so a page reaches across the days his turns fill.

    `search(words, start, end)` returns the turns and exchange summaries whose text holds every
    word, case folded, newest first, one line per row. A page, its closing line included, holds at
    most `PAGE_CHARS` characters; its last line counts the matches that did not fit, as
    `<n> more matches before <time>.`, and `<n> matches.` when all of them fit.

    Args:
        turns: The turn log.
        exchanges: The exchange log of the tool-call summaries.
        time: The time sense, which reads the local times and stamps the lines.
        owner: The owner's name, the label of user turns.
        name: The assistant's name, the label of assistant turns.
    """

    def __init__(
        self,
        turns: TurnLog,
        exchanges: ExchangeLog,
        time: TimeSense,
        owner: OwnerName,
        name: str,
    ):
        self._turns = turns
        self._exchanges = exchanges
        self._time = time
        self._owner = owner
        self._transcript = TranscriptLines(owner, name, time)

    async def read(self, start: str, end: str | None = None, owner_only: bool = False) -> str:
        """Returns one page of the record from `start` up to `end`, ending with where it goes on.

        `owner_only` keeps the owner's turns alone.
        """
        begin, stop = self._start(start), self._end(end)
        body, goes_on = await self._page(begin, stop, owner_only)
        if goes_on is None:
            closing = "End of the record in this range."
        else:
            closing = f"Goes on at {self._local(goes_on)}."
        return "\n".join([*body, closing])

    async def search(self, words: str, start: str | None = None, end: str | None = None) -> str:
        """Returns one page of the turns and summaries holding every word of `words`."""
        begin = self._start(start) if start else 0.0
        stop = self._end(end)
        terms = words.split()
        total = await self._turns.count_containing(terms, begin, stop)
        total += await self._exchanges.count_containing(terms, begin, stop)
        if total == 0:
            return "No matches."
        budget = PAGE_CHARS - SEARCH_CLOSING_CHARS
        limit = FIRST_BATCH
        while True:
            turns = await self._turns.containing(terms, begin, stop, limit)
            summaries = await self._exchanges.containing(terms, begin, stop, limit)
            found = [(turn.t_start, self._transcript.lines([turn], [])) for turn in turns]
            found += [(ex.ts, self._transcript.lines([], [ex])) for ex in summaries]
            found.sort(key=lambda item: item[0], reverse=True)
            page, size, shown = [], 0, 0
            for _, rows in found:
                if shown and size + _size(rows) > budget:
                    break
                kept = rows if shown else _cut(rows, budget)
                page += kept
                size += _size(kept)
                shown += 1
            if shown < len(found) or (len(turns) < limit and len(summaries) < limit):
                break
            limit *= 2
        if shown == total:
            return "\n".join([*page, f"{total} matches."])
        last = f"{self._time.local(found[shown - 1][0]):%Y-%m-%d %H:%M:%S}"
        return "\n".join([*page, f"{total - shown} more matches before {last}."])

    async def owner_extent(self, since: float) -> OwnerExtent:
        """Returns the owner's turns from `since` with the pages of `read` they fill.

        The pages are the rendered size of those turns over the body of a page, so a page that
        ends at a whole turn can make the reading one page longer than the count.
        """
        count, chars, first, last = await self._turns.owner_words(since)
        rendered = chars + count * (OWNER_ROW_FRAME + len(self._owner.label))
        pages = math.ceil(rendered / (PAGE_CHARS - READ_CLOSING_CHARS))
        return OwnerExtent(
            turns=count,
            pages=pages,
            first=None if first is None else self._stamp(first),
            last=None if last is None else self._stamp(last),
        )

    async def _page(
        self, begin: float, stop: float, owner_only: bool
    ) -> tuple[list[str], float | None]:
        """Returns the rows of one page and the time its next row starts, None at the span's end.

        The page takes rows in time order, each summary and each turn as one unit. A unit that
        does not fit ends the page, which then goes on at the unit's stamp. A unit that is longer
        than an empty page is cut at the page's end.
        """
        exchanges = [] if owner_only else await self._exchanges.between(begin, stop)
        budget = PAGE_CHARS - READ_CLOSING_CHARS
        page: list[str] = []
        size, index, seen, limit = 0, 0, 0, FIRST_BATCH
        while True:
            batch = await self._turns.between(begin, stop, limit, owner_only)
            for turn in batch[seen:]:
                units = []
                while index < len(exchanges) and exchanges[index].ts < turn.t_start:
                    units.append(
                        (exchanges[index].ts, self._transcript.lines([], [exchanges[index]]))
                    )
                    index += 1
                units.append((turn.t_start, self._transcript.lines([turn], [])))
                for ts, rows in units:
                    if page and size + _size(rows) > budget:
                        return page, ts
                    rows = _cut(rows, budget - size)
                    page += rows
                    size += _size(rows)
            seen = len(batch)
            if len(batch) < limit:
                break
            limit *= 2
        for summary in exchanges[index:]:
            rows = self._transcript.lines([], [summary])
            if page and size + _size(rows) > budget:
                return page, summary.ts
            rows = _cut(rows, budget - size)
            page += rows
            size += _size(rows)
        return page, None

    def _start(self, text: str) -> float:
        return self._time.parse(text) - START_MARGIN_S

    def _end(self, text: str | None) -> float:
        if text is None:
            return math.inf
        if len(text) == 10:
            day = datetime.date.fromisoformat(text) + datetime.timedelta(days=1)
            return self._time.parse(day.isoformat())
        return self._time.parse(text)

    def _local(self, ts: float) -> str:
        return f"{self._time.local(ts):{MICRO_STAMP}}"

    def _stamp(self, ts: float) -> str:
        return f"{self._time.local(ts):{STAMP}}"


def _size(rows: list[str]) -> int:
    """Returns the characters `rows` take on a page, each row followed by a line break."""
    return sum(len(row) + 1 for row in rows)


def _cut(rows: list[str], room: int) -> list[str]:
    """Returns the leading rows that fit `room` characters; a row cut short ends in `CUT_MARK`.

    Rows after a cut row are dropped; the cut row is the last one kept.
    """
    kept: list[str] = []
    for row in rows:
        if _size([*kept, row]) <= room:
            kept.append(row)
            continue
        cut = room - _size(kept) - 1 - len(CUT_MARK)
        if cut > 0:
            kept.append(row[:cut] + CUT_MARK)
        break
    return kept
