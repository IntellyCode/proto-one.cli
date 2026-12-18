# memory: what persists

**Owns.** `MemoryStore` over one SQLite file `data/jarvis.db` (WAL, sqlite-vec, FTS5, schema 17,
`migrator.py` with a verified snapshot, every call on the `db` thread): `TurnLog` (every turn,
`turn_fts`), `ExchangeLog` (one Haiku summary of the tool calls per fixed exchange),
`ConversationStore`, `ProposalStore`, `KvStore` (watermarks such as `memory_pass.last_ts`),
`SdkRunLog`, `LexiconStore`, `PersonStore`, `PauseLog`. The memory folder `data/memory/`:
`MemoryFolder` (`MEMORY.md`: Facts, Standing preferences, Recent, corrections; the owned-skills
list), `ThreadFolder` (`threads/open/<slug>.md`, `threads/closed/<slug>.md`, the `Thread` model,
the index), `MemoryEdits` (the replace, append, delete, section operations of a reflector reply).
And `Embedder`, the one worker thread that loads and runs EmbeddingGemma on MLX for the process.

**Contract.** Every store that writes turns or lexicon rows reads them back before commit
(`LostWriteError`, D-046). `kept_turns` is the one SQL condition of what memory may read (on the
record, D-162, D-180, D-500). A thread file's first line is its summary; its second line
`Kind: wish|defect` marks a problem thread. Code builds the thread index; the model writes only
text.

**Example.** `threads/open/sleep-mode.md`: line 1 the summary, `Kind: wish`, then `## Said` (the
owner's words quoted), `## Agreed text`, `## Where it stands`, `## Open questions`. Closing it is a
move to `closed/` with a dated reason appended to Where it stands.

**Decisions in force.** D-027 migration; D-046 read-back; D-162, D-180 off the record and kept
turns; D-498 one memory file read whole; D-499, D-522 learned skills in the owner's plugin;
D-500 off record, taught words and silent turns stay out; D-546 exchange summaries; D-557 threads
and time-only intentions; D-559 EmbeddingGemma is the one embedding model; D-568 the Embedder owns
its worker thread.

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

**Tests.** `tests/memory/` (22 files, sample databases built once per session).
