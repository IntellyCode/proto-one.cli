# transcript: the conversation record as dated text

**Owns.** `ConversationReader` (the record by local time, a page at a time) and `TranscriptLines`
(the rows of turns and exchange summaries, each led by its local date and time). It reads
[memory](memory.md), takes the owner's name and the time sense from [personality](personality.md)
and the reply cut mark from [turns](turns.md). Its callers are the reflector and
[interpretation](interpretation.md).

**Contract.** `read(start, end, owner_only)` pages whole turns to 40,000 characters and ends with
`Goes on at <time>.` or `End of the record in this range.`; `owner_only` pages the owner's turns
alone, selected in SQL, without exchange summaries. A row longer than a page ends in ` [cut]`.
`search(words, start, end)` returns matching turns and summaries, newest first, one page.
`owner_extent(since)` counts the owner's turns from a time with the pages they fill, from the text
lengths summed in SQL and `TranscriptLines.owner_size`. Off-the-record turns and their summaries
are on no page.

**Invariant.** memory, personality and turns load without this package.

**Tests.** `tests/transcript/`; `test_layers.py` holds the invariant for memory.
