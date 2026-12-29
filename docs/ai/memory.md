# memory: what persists

**Owns.** `MemoryStore` over one SQLite file `data/jarvis.db` (WAL, sqlite-vec, FTS5, schema 19,
`migrator.py` with a verified snapshot, every call on the `db` thread): `TurnLog` (every turn,
`turn_fts`), `ExchangeLog` (one Haiku summary of the tool calls per fixed exchange),
`ConversationStore`, `NoticeStore` (the `proposals` table), `KvStore` (watermarks such as `memory_pass.last_ts`),
`SdkRunLog`, `LexiconStore`, `PersonStore`. The memory folder `data/memory/`:
`MemoryFolder` (`MEMORY.md`, the owned-skills list), `ThreadFolder` (`threads/open/<slug>.md`,
`threads/closed/<slug>.md`, the `Thread` model, the index), `MemoryEdits` (the replace, append,
delete, section operations of a reflector reply). And `Embedder`, the one worker thread that loads
and runs EmbeddingGemma on MLX for the process; it implements `TextEmbedder` and names its
`Weights`.

**Contract.** The `turns` table holds one row per turn. An assistant row carries `source`
(`system1`, `interjection` or `agent_report`) and `opener_text` (the reflex opener's words as
heard, NULL when no opener played); its `text` holds the whole heard reply, opener included. A
thread file's first line is its subheading, a plain line, and its `## Summary` section holds a few
paragraphs. Further sections follow in this order: `## Kind` (one line), `## Vision`, `## Why`,
`## How`, `## Examples`, `## Where it stands`, `## Open questions`, and `## Said` last. A subject
omits the sections it lacks. `ThreadFolder.check` requires the subheading and a non-empty
Summary. `MEMORY.md` holds the four sections `## Facts`, `## Standing preferences`, `## Recent` and
`## Mistakes`, in that order. A start without `MEMORY.md` writes the file with those four
headings and no entries (`MemoryFolder.create`), and an existing file of any content stays as it
is. Code builds the thread index; the model writes only text.

**Example.** A reply that opened with "Let me check, sir." is one row: `source` `system1`,
`opener_text` "Let me check, sir.", `text` "Let me check, sir. You have the lab at two.". The
index shows an open thread as `### sleep-mode`, its subheading, a blank line and its summary, and a
closed thread as `- sleep-mode: <subheading>`. Closing a thread moves it to `closed/` with a dated
reason appended to Where it stands.

**Decisions in force.** D-027 migration; D-046 read-back; D-162, D-180 off the record and kept
turns; D-498 one memory file read whole; D-499, D-522 learned skills in the owner's plugin;
D-500 off record, taught words and silent turns stay out; D-546 exchange summaries; D-557 threads
and time-only intentions; D-559 EmbeddingGemma is the one embedding model; D-568 the Embedder owns
its worker thread. Schema 19 and the thread format await their D-entry in `docs/DECISIONS.md`.

**Mistakes made here.** A 6,000-character cap with a whole-file rewrite (round 13): the pass now
edits in place, the guard sits far above working size. Retention borrowed from log retention
(round 14): nothing of tool output is stored but one summary per exchange.

**Complexity leaks.** `Embedder` serves `reflex` and `audio` as a model runtime; it sits here for
its thread, not for persistence. The schema still holds the full Jarvis's tables (intention kinds
`cue`, `night`, `curiosity`, people, memories); the lean code writes only the tables above.

**State on 2026-12-18.** `MEMORY.md` 55 KB; 17 open and 8 closed threads; 6 problem threads
(4 wish, 2 defect).

**Tables the lean code writes.** `turns`, `turn_fts` (TurnLog), `exchange_summaries` (ExchangeLog),
`conversations`, `proposals`, `intentions`, `sdk_runs`, `lexicon_*`, `persons`, `pauses`, `kv`.

**Tests.** `tests/memory/` (18 files, sample databases built once per session).
