# Flow: memory and threads

What the owner said becomes, in the background, lasting text System 1 reads at its next session.

1. **Turns.** `ReplyTask` writes each committed user and assistant turn to `TurnLog`
   (spoken words only; rewound drafts never enter). `ExchangeSummarizer` writes one Haiku summary
   of an exchange's tool calls to `exchange_summaries` once the exchange is fixed.
2. **The reflector runs** (`reflector/reflector.py`) at a normal start, at each handover and at
   shutdown: one Sonnet query, no tools, effort medium. Its message: today's date, the character
   essay, the responder brief, the default preferences, `MEMORY.md`, owned skills, every thread
   whole, a `# Review today` section (each open thread's slug, last change, open questions), a
   `# Held for later` section (each open clock intention), and the earliest `max_turns` on-record turns
   after `memory_pass.last_ts`, with their exchange summaries. Its system prompt:
   `config/prompts/reflector.md` plus the `landau-thinking` and `skill-template` skills.
3. **Its reply** is `NOTHING NEW` or `=== <path>` blocks: `MemoryEdits` operations on `MEMORY.md`
   or a thread, a whole new thread or skill, `=== close threads/open/<slug>.md` with a one-sentence
   reason, or `intentions/<slug>.md` with a `due:` local time. `Notes.apply` writes them, refuses a memory
   file over `max_chars` (its turns wait), `Intentions.hold` stores the intentions,
   and the watermark moves to the last turn read.
4. **System 1 reads** at session start: the defaults file and `MEMORY.md` whole
   (`StandingSections`), then the thread index appended by code (open threads with their summaries,
   closed threads as subheading lines) under `## Threads`, and open clock intentions under
   `## Held for later`. It loads a thread whole with `recall_thread`. Due intentions arrive
   through `IntentionClock` as notices.

**Interpretations (experimental, D-595).** With `experimental.interpretation` on, a run at night or on
request reads the record and writes interpretations under `memory/interpretations/`; System 1 reads their
index at session start and one whole with `recall_thread` ([interpretation](interpretation.md)).

**Where a finding goes.** The reflector writes to `MEMORY.md`, `threads/open/<slug>.md`,
`threads/closed/<slug>.md` (on a close), `skills/<slug>/SKILL.md` and `intentions/<slug>.md`. The
reflector prompt sets which content goes to which path.

**Decisions.** D-498, D-510/D-513 (Sonnet, edits in place), D-545, D-546, D-557, D-565.

**Self-improvement rests here.** Problem threads are stage 2's accumulation store; the planning
step reads them. Measured failures of the earlier pass: `research/notes/r14_memory_failures.md`
(of repeated preferences 4 never written, 3 bare, 5 broken, 1 contradicted, 6 held). Thread
closing: `threads_closing_study.md`, `r16_thread_review.md`, `r16_threads_replay.md`.

**Open.** Whether the threads and `MEMORY.md` hold what matters (the 2026-12-18 discussion); a
redesign with examples from real turns, replayed on the 2026-12-05 evening; generated skills
unchecked since round 13.
