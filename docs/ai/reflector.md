# reflector: the memory pass

**Owns.** `Reflector` (`reflector/reflector.py`): one background Sonnet query, no tools, effort
medium, that reads the turns since `memory_pass.last_ts` and returns the changes to `MEMORY.md`,
the threads, the skills the pass owns and the timed intentions. `ReplyBlocks` parses the
`=== <path>` blocks of the reply. `TranscriptLines` renders the turns and exchange summaries as the
reflector reads them. The routing rules (what goes to memory, a thread, a skill or
an intention) live in `config/prompts/reflector.md`.

**Contract.** In: the message holds today's date, the character essay, the responder brief, the
default preferences, `MEMORY.md`, the owned skills, every thread whole, `# Review today` (each open
thread's slug, last change and Open questions), `# Held for later` (each open clock intention as
`<local time> | <text>`), the owner's other skills named in the conversation, and the earliest
`max_turns` turns after the watermark with their exchange summaries (off-the-record ones left out). Out: `NOTHING NEW`, or one
`=== <path>` block per changed file. A block `=== close threads/open/<slug>.md` closes the thread
with its reason appended to Where it stands. A block `=== intentions/<slug>.md` opens a clock
intention, its first line `due: YYYY-MM-DD HH:MM`, read in the configured time zone through the
`parse` the brain passes in. Exchange summaries whose turn is off the record, silent turns included,
are left out of the message. Code validates each thread, applies the edits,
stores the files through `MemoryFolder` and `ThreadFolder`, and moves `memory_pass.last_ts` to the
last turn read. A failed run logs and leaves its turns for the next run. With no stored
`memory_pass.last_ts`, a run reads the earliest `max_turns` turns of the database: an empty
database makes no model call and stores no position, and a database with turns folds from its
oldest turn, one `max_turns` batch per run.

**Example.** The reflector reads a reply that opened with a reflex opener. Its transcript shows two
rows:

```text
[10:02] Jarvis [reflex]: Let me check, sir.
[10:02] Jarvis [reply]: You have the lab at two.
```

The owner's lines read `<owner>: <text>` and the other assistant parts read `[interjection]` and
`[agent report]`.

**Decisions in force.** D-498 one memory file read whole; D-510, D-513 Sonnet edits in place;
D-546 exchange summaries in the message; D-557 threads and time-only intentions; D-565 the reflector
keeps agreed text and closes threads by the next step. The repair of 2026-12-18 (threads with a
subheading and a Summary, schema 19, the source of each turn) awaits its D-entry in
`docs/DECISIONS.md`.

**Mistakes made here.** A 6,000-character cap on `MEMORY.md` (round 13): the file reached it in a
day. The guard now sits far above working size, and the pass edits in place. An unread skill
accepted from the pass (round 13): a skill holds a recurring task; facts and preferences go to
`MEMORY.md`. Stale and development context written into the prompt (round 13): the prompt states
the pass's task once.

**Complexity leaks.** The reply grammar carries three block kinds (operations, whole file,
close and intention) in one text, so the parser and the apply step each branch on the path prefix.
`_message` builds the sections from five stores; the character and responder text pass through
unchanged from `personality`.

**Open.** Reflector quality on the replayed conversations since 2026-12-05 (the acceptance run of
the repair). Whether the thread format holds for practical threads with few sections.

**Tests.** `tests/reflector/` (`test_reflector.py`, `test_reply_blocks.py`,
`test_transcript_lines.py`). Prompt: `config/prompts/reflector.md`.
