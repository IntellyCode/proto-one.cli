# Decisions: Database, word list, off the record, embedder

- The database holds what is read; the owner's words are files he can edit (D-585).
- An upgrade runs one frozen step per version after a snapshot (D-027, D-585).
- Off-the-record turns stay out of every pass (D-162, D-500).
- One embedding model, on its own thread (D-559, D-568).

## D-021 Lexicon: greedy decoding plus a post-hoc matcher
**Status:** accepted, 2026-11-07, orchestrator.
**Amended by:** D-585, D-589, D-593.
**Decision:** a matcher runs once on each final: exact term protects, active alias replaces, then a
spelling (0.55) plus phonetic (0.45) score over active terms, threshold 0.30 (0.12 for ordinary
words). Partials stay raw. The word list is files (D-585, D-589), and terms are compared by their
written form (D-593).
**Why:** greedy decoding keeps the punctuation that Claude reads. Measured: 101 of 126 term
occurrences right, 0 wrong, 0 control sentences changed, 0.58 ms (`research/notes/lexicon.md`).
**Dropped:** the parakeet-mlx word booster under beam decoding (112 of 126, +0.24 s median, final
punctuation lost in 45% of utterances) and a Haiku clean-up pass over each final.

## D-027 Schema migration with a verified snapshot
**Status:** accepted, 2026-11-07, orchestrator.
**Amended by:** D-585.
**Decision:** `PRAGMA user_version` versions the schema; before a step the migrator copies the
database through the backup API, checks row counts, and rolls back on any mismatch, keeping the
snapshot. The steps are one frozen file per version (D-585).
**Why:** SQLite changes a CHECK constraint by rebuilding the table, and the data is the owner's.
**Dropped:** a fresh database for a new schema, which loses conversations and memories.

## D-046 Every store reads back what it wrote before commit
**Replaced by:** D-585.
Every store read back each column it wrote before commit, after verifiers reproduced silent lost
writes. The tests of each store verify its writes (D-585).

## D-051 The owner's repeat activates a lexicon alias at once
**Status:** accepted, 2026-11-08, orchestrator.
**Amended by:** D-585, D-589.
**Decision:** a correction the owner repeats in one conversation, or a typed spelling after a
mishearing, activates the alias immediately. A correction is appended to his word list (D-585,
D-589).
**Why:** his corrections are the authority on his own vocabulary.
**Answers:** a two-conversation floor left the word list at six aliases after several corrections.

## D-162, D-180 Off the record is a span; kept turns are one condition
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-500, D-533, D-585.
**Decision:** `off_record` marks the conversation's turns until the owner's word or the
conversation's end. Every pass reads one SQL condition on the turns (on the record, not forgotten),
`memory/kept_turns.py`; the span is a column of the conversation and forgotten source turns are off
the record (D-585). System 1 keeps hearing the conversation.
**Why:** a span that outlives its conversation leaves later ones out of memory until switched back;
one condition changes what memory takes in at one place.

## D-211 The lexicon holds no fillers
**Status:** accepted, 2026-11-13, Denis.
**Decision:** filler words stay out of the lexicon and are never corrected. The matcher and the
alias guard work from spelling, sound and the ordinary-word list.
**Why:** a filler list broke matcher windows and refused aliases.

## D-500 Off the record, taught words and silent turns stay out of memory
**Status:** accepted, 2026-11-26. Extends D-498.
**Amends:** D-162, D-498.
**Amended by:** D-546, D-576, D-585.

**Decision:** System 1 holds two tools beside its others, served through `Brain`'s `extra` hook by
`MindBuilder`. `off_record` (`RecordTools`, `brain/record_tools.py`) takes the conversation off
the record: with `on` true it marks the asking turn and opens the turn log's span on the
conversation (`TurnLog.begin_off_record`), after which `TurnLog.append` stores every turn of that
conversation with `off_record` set; with `earlier` true the two turns before the asking turn join;
`on` false ends the span, and a new conversation starts on the record. `kept_turns` leaves
off-record turns out of `MemoryPass`, `MemorySeed` and every other pass. `lexicon_correct`
(`LexiconTools`, `brain/lexicon_tools.py`) calls `Lexicon.correct_now(heard, meant)`: `meant`
becomes an active term with source `correction` **(the word list is a file, D-585, D-589)** when its
spelling is new, `heard` an active owner
alias of it at confidence 0.9 (`LexiconStore.upsert_alias`), and the matcher reloads; a `heard`
that is a single ordinary word or spells a stored term stays as heard. A reply of `<|nothing|>`
marks the user turns it answered off the record (`CommitSequence`, `TurnRecorder.withhold`),
**(`ReplyTask` does this, D-576)** so
speech meant for someone else stays out of memory; `memory_pass.md` states that the memory
records what the owner said to Jarvis and about himself.

**Why:** the full Jarvis (tag `full-jarvis-2026-11-26`) held both tools; the stored columns and
the lexicon matcher remained after the lean cut. One `off_record` flag serves both kinds of
withheld turn, so every reader of kept turns honours both.

## D-559 EmbeddingGemma on MLX is the one embedding model
**Status:** accepted, 2026-12-06; Part 2 of the reflex plan builds on it.
**Amends:** D-542.
**Amended by:** D-582, D-585.

**Decision:** One text embedding model is loaded per process:
`mlx-community/embeddinggemma-300m-bf16` (EmbeddingGemma-300M, 768-d) through `mlx-embeddings` with
`mlx-lm`, at the snapshot `EMBED_REVISION` in `models/`. `Embedder.embed_texts` is the only
embedding path; `TurnLog` writes no `turn_vec` row, and `turn_vec` stays in the schema unwritten.
**(schema 20 drops it, D-585; the embedder is a machine driver, D-582)** fastembed and
nomic-embed-text-v1.5 leave the project.

**Chosen option:** `Embedder(model_name, cache_dir)` over `mlx_embeddings.load`; the model's output
`text_embeds` is unit-length, so the embedder returns it unchanged. The address classifier uses the
`CLASSIFICATION` prefix (`task: classification | query: `) and `C=64` with balanced classes.

**Basis:** Step 1 of the reflex plan measured the load on a worker thread at 1.20 s and embeddings
from the event-loop thread at 8.5 / 9.8 / 18.5 ms for 4 / 25 / 120 words. `mlx-embeddings` loads the
Gemma weights only with `mlx-lm` present. The address classifier, trained on the owner's 1,200
labelled sentences and 1,181 generated ones, scores on the shipped head (mean F1, log / all): nomic
0.916 / 0.974 at C=16; EmbeddingGemma 0.913 / 0.977 at C=64.

## D-568 The Embedder owns its worker thread
**Status:** accepted, 2026-12-17; round 16, reflex v3.1.

**Decision:** The orchestrator decided the following.
- The `Embedder` owns a one-thread executor named `embedder`. Every load and every embedding of the
  process runs there, one at a time.
- `await Embedder.embed(texts)` serves loop code: `Reflex.opener` and `Responder._opener` are async
  and the opener enters the query as before. `Embedder.embed_texts(texts)` serves synchronous
  callers (the address classifier, the trainer and tools): it submits to the executor and waits, and
  runs inline when called on the worker thread itself (the warm-up inside the load). `load_async`
  loads on the worker at startup; `close` stops it at shutdown.
- The address classifier and its chain (`NameGate`, `MutedNameSearch`, `SpeechInput._process`,
  `TurnController._submit_text`) stay synchronous: its muted path is per-block audio code on the
  loop, and a judgement of about 9 ms on 20-word windows costs the loop what it cost before.

**Why:** On the loop a reflex judgement stalls the loop for its whole length (loop lag p50 37 ms,
max 101 ms over 200 real rows; the loop carries the Textual UI, the bus, the turn ticks and the
Silero VAD per block). On a one-thread executor the loop lag stays at idle level (p50 0.7 ms) with
the same judgement latency (p50 35 to 38 ms), and two MLX calls into the embedding model never
overlap (`research/notes/r16_reflex_v31_loop_study.md`). After the change, the real `Reflex`
awaiting the real `Embedder` (section "After the change" of that note): judgement p50 29.0 ms, loop
lag during judgements p50 0.66 ms, p99 1.9 ms, max 3.6 ms; with a second MLX thread on the GPU
judgement p50 119.0 ms, loop lag p99 7.8 ms, max 27.1 ms.

**Answers:** rounds 15 and 16 ran each Gemma judgement on the event loop and called a move "free"
before measuring: measure loop lag first.

## D-585 The database holds what is read, and the owner's words are files
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-027, D-046 and D-162.
**Replaces:** D-046.
**Amends:** D-021, D-027, D-051, D-162, D-500, D-546, D-559, D-571.
**Amended by:** D-589, D-593.

**Decision:** Schema 20 holds conversations, turns, corrections, exchange summaries, intentions,
notices, SDK runs and `kv` (the owner's name included). Source turns of forgotten memories are off
the record, and an off-the-record span is a column of its conversation. The lexicon is
`data/lexicon.yaml` and `data/lexicon_known.txt` over the shipped `config/lexicon.yaml`.
`memory/migrations/` holds a runner and one frozen step per version; a snapshot taken before a step
is kept. Writes are verified by the tests of their stores. `sqlite-vec` is a development
dependency, for the tests that build old files.

**Why:** Every table has a reader, the owner can read and edit what Jarvis takes his words to be,
and a new version is one new file.

**Assumptions:** The owner's file holds no bridge text on a turn with an opener, and every open
intention has a clock trigger (unmeasured on his data).

## D-593 A term is its written form, and a stop holds until his next message
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-585, D-587 and D-589.
**Amends:** D-021, D-585, D-587, D-589.

**Decision:** Two word-list entries are one term when their text matches without case, accents and
spacing; digits and signs count. The matcher hears by letters: each spoken form reads as its own
term, terms of one letter key are one fuzzy target (the later one), and the bare key stays as
heard. A message to an agent that is stopping wakes it once its process has closed; a later stop
keeps it stopped, and a deleted agent takes no message. A `Toolset` with two tools of one name
refuses to build. The reflector's byte-for-byte record of D-587 leaves; its behaviours are tests
of the reflector.

**Why:** GPT-4 and GPT-5 are two things he names, what is said to an agent arrives, and an approval
by name covers one tool.

**Assumptions:** None of his terms differ only in spacing while meaning two things.
