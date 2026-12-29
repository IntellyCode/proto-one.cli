# memory: what persists

**Owns.** `MemoryStore` over one SQLite file `data/jarvis.db` (WAL, schema 20, every call on the
`db` thread): `TurnLog` (every turn and its corrections), `ExchangeLog` (one Haiku summary of the
tool calls per fixed exchange), `ConversationStore`, `NoticeStore` (`notices`), `KvStore`
(`memory_pass.*` positions, `owner.name`, the usage record), `SdkRunLog`. And `Embedder`, the one
worker thread that loads and runs EmbeddingGemma on MLX for the process; it implements
`TextEmbedder` and names its `Weights`. The files of `data/memory/` belong to [notes](notes.md).

**Tables.** `conversations` (span, `off_record`), `turns`, `corrections`, `exchange_summaries`,
`intentions` (owned by `intentions`), `notices`, `sdk_runs`, `kv`. Every column has a reader or
records what happened in a turn.

**Readers.** `TurnLog.between(start, end)` and `TurnLog.containing(words, start, end, limit)` read
turns on the record, `ExchangeLog.between(start, end)` the summaries in a span; both leave out
off-the-record turns. An exchange summary's `ref` is a turn id or an utterance id: an off-the-record
turn is found by either, so its summaries are left out of `ExchangeLog.after` and `between`.
`ConversationReader` (`memory/conversation_reader.py`) reads the record by local time:
`read(start, end, owner_only)` pages whole turns to 40,000 characters and ends with
`Goes on at <time>.`; `owner_only` pages the owner's turns alone, selected in SQL, without
exchange summaries; `owner_extent(since)` counts his turns from a time with the pages they fill,
computed in SQL from the text lengths;
`search(words, start, end)` returns matching turns and summaries, newest first, one page.
`TranscriptLines` (`memory/transcript_lines.py`) renders the rows both readers and the reflector
read, each led by its local date and time.

**Contract.** The `turns` table holds one row per turn. An assistant row carries `source`
(`system1`, `interjection` or `agent_report`) and `opener_text` (the reflex opener's words as
heard, NULL when no opener played); its `text` holds the whole heard reply, opener included. A turn
appended while `conversations.off_record` is set is stored off the record, so a span holds across a
reload.

**Example.** A reply that opened with "Let me check, sir." is one row: `source` `system1`,
`opener_text` "Let me check, sir.", `text` "Let me check, sir. You have the lab at two.".

## Versions

`migrations/migrator.py` creates a new file from `schema.sql`, and takes an older one up one step
per version after a snapshot, kept once a step commits; each step is one transaction that writes
its version. To add
version 21:

1. Change `schema.sql`, the present schema.
2. Write `migrations/to_21.py` with `run(connection, version, data_dir, config_dir)`. Its SQL is
   its own text: it imports no record, column list or schema that can change. It checks the row
   counts of what it copies.
3. Append `(21, to_21.run)` to `STEPS`.
4. Test it in `tests/memory/test_to_21.py` on a file the previous schema builds
   (`tests/memory/version_19.py` is the pattern), with a failure injected before the commit, and
   compare the shape of the upgraded file with a new one.

**Decisions in force.** D-585 schema 20 and the steps; D-027 snapshot; D-162, D-180 off the record;
D-500 off record, taught words and silent turns stay out; D-546 exchange summaries; D-557 time-only
intentions; D-559 EmbeddingGemma; D-568 the Embedder owns its worker thread.

**Mistakes made here.** Retention borrowed from log retention (round 14): nothing of tool output is
stored but one summary per exchange.

**Complexity leaks.** `Embedder` serves `reflex` and `audio` as a model runtime; it sits here for
its thread.

**Tests.** `tests/memory/`; `version_19.py` builds a version-19 file with every kind of row.
`test_conversation_reader.py` and `test_transcript_lines.py` cover the readers and the line format.
