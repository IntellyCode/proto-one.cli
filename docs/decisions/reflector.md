# Decisions: Notes: the reflector, skills, intentions

- `MEMORY.md` is read whole at each session start; the reflector keeps it on Sonnet (D-498, D-513).
- Subjects are thread files with a summary; `Notes` alone owns the files (D-557, D-571, D-587).
- The owner's own skills change on his word (D-499).

## D-125, D-128 Intentions: what Jarvis holds to do later
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-557, D-572, D-587.
**Decision:** an intention is held in the `intentions` table and proposed when due; a reminder
closes once delivered. Intentions are clock ones only (D-557), a due one is a `Notice` that stays
until told (D-572), and a reminder missed while Jarvis was closed is told at the next start with
its time. `Intentions.hold` stores it for the tool and the reflector (D-587).
**Why:** "remind me at nine" survives restarts, and the need is met when he hears the reminder; an
in-memory queue empties on a reload.

## D-498 One memory file, read whole, kept by a memory pass
**Status:** accepted, 2026-11-26. D-510 amends the model, the reply, the cap and the start and
shutdown timing.
**Amends:** D-510.
**Amended by:** D-500, D-510, D-512, D-513, D-545, D-557, D-571, D-587.

**Decision:** `data/memory/MEMORY.md` holds everything Jarvis remembers about the owner, and
`CoreLayers` places it whole under "## My memory" in every System 1 session prompt, **(under `# What
you remember about <owner>`, D-545)** after the
home section. `MemoryPass` runs on the `memory` role (Sonnet, effort medium, no tools) at
shutdown **(the pass is the `Reflector`, D-557)** within `memory_file.shutdown_timeout_s`, at each
handover as the summary is folded, and
at start, where it catches up turns a cut-short pass left and System 1's session waits for it up
to `memory_file.start_timeout_s` before it opens, **(the start never waits, D-510)** the rest
running on in the background. Each run reads the kept turns after
the stored `memory_pass.last_ts`, the latest `memory_file.max_turns`, and rewrites the file
whole: it adds, edits, merges and deletes lines, within `memory_file.max_chars`; a reply over the
cap goes back once to be shortened. **(a result over the guard is refused, D-510)** The file has
three sections with three rules. **(four sections: Facts, Standing preferences, Recent, Mistakes,
D-571, D-587)** Facts hold what
stays true until it changes (people, projects, the owner's devices and their specs, decisions
taken); the pass edits a fact when it changes and records no one-off event. Standing preferences
hold each preference with its scope ("when designing CAD"); a preference enters when the owner
states it as standing ("from now on", "always", "I prefer") or when it recurs across
conversations, and a preference about one kind of task goes to that task's skill by the D-499
path. Recent holds at most 15 dated lines (`RECENT_LINES`) on what is going on lately and how it
feels; older lines are condensed, then dropped. `## Corrections waiting for a skill` and
`## Proposed rules` follow. **(`## Mistakes` follows; proposed rules are gone, D-512, D-571)**
`MemoryFolder.write` refuses a file without these sections in this
order or with a Recent section over its cap. Jarvis acts first unless a standing preference says
otherwise. A stored reply moves the mark; a failed run leaves its turns
for the next.

Seed: `MemorySeed` writes the first file **(the seed left on 2026-12-28: a first start writes an
empty file with its headings)** in one Sonnet query from the active facts, preferences,
lessons, stances and notes, the persons and the gist titles of the old database (opened
read-only) and the latest `memory_file.max_turns` turns, condensed to the three sections. It runs
at the first start when `MEMORY.md` is absent, and as `uv run jarvis memory-seed`, which exits 1
when the file exists.

**Why:** System 1 reads the file at session start and after the handover, so a pass at those
moments keeps every session current with one model call per conversation.

**Answers:** round 13 approved a 6,000-character cap with a whole-file rewrite; the file reached it
within a day and the pass failed (D-510).

## D-499 Learned skills in the shared skills folder, owned by a manifest
**Status:** accepted, 2026-11-26.
**Amends:** D-461.
**Amended by:** D-510, D-512, D-522, D-571.

**Decision:** the same pass learns from the owner's corrections per kind of task. The first
correction of a kind waits in the memory file under "## Corrections waiting for a skill"; the
second creates a skill from the owner's skill-template (read from `memory_file.skills_dir`,
`~/.claude/skills` by default) **(the owner's plugin folder, D-522)** carrying both as mistake
entries; a skill the pass owns gains one
entry per later correction or stated practice. A pattern
across entries becomes a rule line marked *(proposed)*, listed under the memory file's
"## Proposed rules"; **(proposed rules are gone, D-571)** the owner's yes or no in conversation
reaches the next pass, which promotes
or deletes it. `data/memory/skills.json` lists the skills the pass created; `MemoryFolder.write`
edits those, creates new ones, and changes any other existing skill only when the reply quotes
the owner's words naming that skill and the words stand in a user turn of the run. System 1
loads the shared folder through `skills.owner_plugin_dir`.

**Amended (2026-11-26):** the skills folder is a git repository. `SkillsHistory`
(`memory/skills_history.py`, used by `MemoryFolder`) commits the owner's uncommitted changes as
`Owner edits` under the repository's default identity at each pass run and before the pass writes
a skill; each skill the pass writes is its own commit, authored and committed by
`Jarvis <jarvis@localhost>`, with the pass's `summary:` on the skill's path line as its message.
A skills folder without a repository logs one INFO line and writes without history; a failing git
command logs a warning and the write stands.

**Why:** every Claude Code session shares the skills, the owner never has to write one himself,
and his own skills change only on his word, enforced in code.

**Answers:** round 13 accepted skills the pass wrote without reading them against the owner's
definitions: a skill holds a recurring, context-dependent task; facts, preferences and mistakes go
to memory, hearing fixes to the word list. A scratch run of the pass wrote into the owner's real
skills folder: a scratch run points every write path at scratch copies.

## D-510 The memory pass edits, runs on Haiku and skips reloads
**Status:** accepted, 2026-11-27. Amends D-498 and D-499.
**Amends:** D-498, D-499, D-508.
**Amended by:** D-498, D-512, D-513, D-571, D-587.

**Decision:**
- A reload carries its state across the restart. `HandoverState.point` holds System 1's latest
  transcript point, `Responder.snapshot()` keeps it after `close()`, and the restarted
  responder opens its session with that point as the rewind, keeping the transcript until the
  conversation ends and deleting every other transcript of its working folder
  (`SessionFiles.clear(keep)`). `AppLifecycle._end_conversation` runs no `delete_transcripts()`
  on a reload, `Brain.close(reloading)` runs no memory pass at a reload, and `Brain.start` runs
  no catch-up after `Brain.restore`. A start without a restored state is a normal start: the
  catch-up runs in the background and the start never waits for it. `memory_file.start_timeout_s`
  leaves; `memory_file.shutdown_timeout_s` is 300, a guard against a hung connection (a full
  pass over 100 turns takes about 104 s).
- The `memory` role runs Haiku at medium effort. **(Sonnet, D-513)** The pass's system prompt,
  written to
  `<run_dir>/memory/system_prompt.md`, holds the whole text of the owner's `landau-thinking` and
  `skill-template` skills, read from `memory_file.skills_dir`, ahead of `memory_pass.md`.
- The reply holds one `=== <path>` block per changed file. A block of operations edits
  `MEMORY.md` or an existing skill: `--- replace` (exact old text, a line `+++`, new text),
  `--- append ## <Heading>`, `--- delete` and `--- section ## <Heading>`. A block of plain text
  is a whole file, as a new skill is. `MemoryEdits` (`memory/memory_edits.py`) parses and
  applies the operations to the current text; each applies exactly once or is skipped with an
  INFO line naming it. A file the edits leave unchanged drops out of the write. Owner-skill
  protection, `instructed:`, summaries and one git commit per skill stand.
- `memory_file.max_chars` is a guard of 160000 characters (about 40k tokens). A result over the
  guard, or a Recent section over `RECENT_LINES`, is refused with a WARNING and its turns wait
  for the next run. The shorten requests and `SHORTEN_TRIES` leave the pass; `MemorySeed` keeps
  its one shorten request. **(`MemorySeed` left on 2026-12-28)**

**Why:** a reload keeps the conversation going, so its turns and System 1's session continue
into the next run; Haiku with the owner's method skills reads the whole memory at a low cost per
run, and edits keep each run's output short.

## D-513 The memory pass runs on Sonnet
**Status:** accepted, 2026-11-27. Amends D-510.
**Amends:** D-498, D-510.

**Decision:** the `memory` role runs Sonnet at medium effort (`claude.roles.memory: sonnet`).

**Why:** on the same input, Haiku invented a correction in one of three passes and pasted a task
result into a skill in another; Sonnet with three prompt lines gave the same clean result twice.

## D-546 The memory pass reads the earliest turns and the exchange summaries, and keeps wishes in a problem file
**Status:** accepted, 2026-12-02.
**Amends:** D-500.
**Amended by:** D-557, D-571, D-585.

**Chosen option:** `MemoryPass` reads `TurnLog.earliest_after(last_ts, max_turns)` **(the pass is
the `Reflector`, D-557)** with
`max_turns` 2000, the earliest kept turns after `memory_pass.last_ts`, so a capped run leaves the
rest for the next run. Each turn line is followed by the summaries of `ExchangeLog.between` stamped
before the next turn, as `(<name>'s tools: <summary>)`. The message carries three fixed texts that
the pass reads and builds on: `# The character` (the preset's essay through `CoreCharacter`, as
System 1 receives it), `# The responder brief` (`responder.md` with its includes resolved and its
`{tool_summary}` line dropped) and `# How you speak and act by default` (the shipped preset, read
through
`default_preferences_path`). A lesson that a fixed text already states is written as a reference
to that text by its words or its scope; a lesson that contradicts one is written as the owner's
current preference and ends with `[Overrides: <scope or quoted words>]`. Each run logs the count
of `[Overrides:` lines in the memory file after its write at DEBUG as `overrides=`. Standing
preferences and mistakes take the lesson shape: scope, principle, reason, example, weight. **(every
rule carries its record, D-571)** A
`=== problems.md` reply block appends its entries to `problems.md`, the file of capability wishes
and shipped defects. **(wishes and defects are threads, D-557)**

**Why:** the earliest turns keep every capped run's span contiguous, and the default preferences
join the message, so the pass sees the owner's lines beside the defaults and aligns scopes to them.
`TurnLog.after` keeps the latest turns for `MemorySeed`, which seeds a memory file from the most
recent conversation.

**Answers:** round 14 reported 3,698 turns that never reached memory as a memory failure; they
predate the pass and fall in the 10-minute-reset period before D-533. A finding is read against the
decisions of its period.

## D-557 The reflector keeps threads, and intentions hold by time
**Status:** accepted, 2026-12-06; the acceptance replay of the 2026-12-05 evening and Denis's
text-mode test are pending.
**Amends:** D-125, D-498, D-545, D-546.
**Amended by:** D-571, D-587.

**Decision:** The memory pass is the reflector (`Reflector`, `config/prompts/reflector.md`). Each
subject of a conversation is a thread, one file under `data/memory/threads/open/` or `closed/`,
whose first line is its summary. Wishes and defects are threads marked `Kind: wish` or `Kind:
defect`; **(the thread form is D-571's; `Notes` owns the files, D-587)** Problems live as threads,
and `problems.md` stays on disk as it was. System 1 receives the thread index and the open clock
intentions in its session prompt, under `## Threads` and `## Held for later`, and loads a thread
whole with `recall_thread`. The reflector's message holds every thread and neither the index nor the
intentions. `hold_intention` takes `text` and `at`; cue intentions reach no model.

**Chosen option:** The reflector's reply carries thread blocks beside the `MEMORY.md` and skill
blocks. A plain-text block creates a thread and a block of `MemoryEdits` operations edits the thread
of its slug and stores it in the folder of its path, so a path in the other folder moves it.
`ThreadFolder` validates each thread path and slug before any write, refuses a new thread whose slug
exists in either folder, and writes each file atomically. `Intentions.held` formats the open clock
intentions as `<time> | <text>`.

**Why:** A cue intention reached no model: its one consumer, System 2, is absent from the lean
Jarvis, and `problems.md` was written and never read. A subject that comes back revises one thread
in place, and the wishes and defects sit beside the discussions they came from. One store with one
edit path keeps the moving parts few.

**Assumptions:** Sonnet follows the thread block format as reliably as the `MEMORY.md` operations
(unmeasured; the acceptance replay tests it). The whole thread texts fit the reflector's message for
now; the run logs their count and total characters at DEBUG. The 11 open cue intentions and the 5
`problems.md` entries are converted by hand at deploy, on Denis's word for each.

## D-565 The reflector keeps agreed text and closes threads by the next step; the character defends or concedes in two shapes; Mail reads the box first
**Status:** accepted, 2026-12-16.

**Chosen option:** Each thread holds an `## Agreed text` section with the last wording, figure or
date the owner approved, verbatim. `Open questions` holds only what the owner left unsure; the
reflector's own checks are done in their turn, and its own views sit under `Said`. A thread closes
when its discussion ended with the next step known, when its action is done in the world, or when
the next step is the owner's alone. A waiting-on item stays open until its date and closes by
default on the day after. Each run reviews every open thread against today's date and changes a
thread only through a turn about its subject or a change in its own state. A reply holds a timed
intention through an `intentions/<thread-slug>.md` block: its first line is `due: YYYY-MM-DD HH:MM`,
and code stores the rest as an open clock intention in `IntentionStore`; a thread slug holds one
open intention (the kv key `memory_pass.intention.<slug>` names it), and a new block for the slug
closes the earlier one as dropped. The character (`config/presets/jarvis.md`) answers a challenge in
one of two shapes, holding the view with its reason or giving way with the mistake, why it was made
and why the owner's version is better; a position stays until both agree it was wrong.
`responder.md` holds five example replies in varied subjects, one rewritten from the owner's real
turns. The Mail tool descriptions point a search for an email to the Sent mailbox or the named
mailbox first, and `mail_search` serves an unknown box.

**Why:** The round-16 review found the last agreed wording lost across a thread's revisions, threads
closed while their reply was still due, and agreement given without a reason
(`research/notes/accumulated_week_study.md`, Pair D). The thread rules and the character state the
moves the owner's corrections asked for, and the timed intention is the only path the reflector has
to a time.

**Assumptions:** The reflector follows the new sections when it runs on the real model; the
acceptance run on a scratch copy of the week (every untouched thread byte-identical apart from a
closing) is not yet measured. The example replies are invented, so the model learns the move and not
a wording.

## D-571 Memory and threads carry principles, their sources and their records
**Status:** accepted, 2026-12-18; spec and code plan from the memory audit with Denis (scratch
copies of `memory_repair_spec.md` and `memory_repair_arch.md`, rulings R1-R4).
**Amends:** D-498, D-499, D-510, D-512, D-546, D-557.
**Amended by:** D-585, D-587.

**Denis, 2026-12-18:** "We are not arguing about positions. We are talking about principles. ...
the vision, the goal, the why of the goal, maybe the how ... and then the examples."

**Decision:** Every turn row records its `source` (`owner`, `system1`, `interjection`,
`agent_report`); a reply stays one row and `opener_text` holds the words the reflex spoke (schema
19). The reflector reads `{name} [reflex]`, `[reply]`, `[interjection]`, `[agent report]` lines,
so a correction of the reflex becomes a defect thread. A thread opens with a one-line subheading
and `## Summary`, then Kind, Vision, Why, How, Examples, Where it stands, Open questions for the
planner, Linked threads and Said; `ThreadFolder` alone reads and validates that form, **(behind
`Notes`, D-587)** and the index
shows open threads with their summary and closed threads with their subheading. A hub thread joins
the threads of one discussion. Reminders are intentions; the reflector sees the held list.
MEMORY.md has four sections; a mistake is the reasoning that failed with its why; every rule
carries its record (situations, times held, dated corrections, edge cases), a change of action
restarts its count and an edge case keeps it; proposed rules and their confirmation are gone. The
reflector moved out of `brain` into `src/jarvis/reflector/`.

**Why:** The audit of 2026-12-18 read every thread against its source turns: reasoning threads
kept 180 of 4,300 words and dropped the owner's examples, reflex misfires became System 1
preferences, wishes lacked Kind, one discussion's connecting ideas fell between threads, and the
index hid which threads were open.

**Assumptions:** The index with open summaries fits the session prompt (its size is logged at
DEBUG and measured in the replay). Old merged rows stay `system1` with no opener; the one-off
replay rewrites the threads written from them.

**Answers:** the reasoning threads kept 180 of 4,300 words (the audit above).

## D-587 The notes have one owner
**Status:** accepted, 2026-12-29; Denis's live test is pending.
**Amends:** D-125, D-498, D-510, D-512, D-549, D-557, D-571.
**Amended by:** D-593, D-595 (the notes also hold the interpretations).

**Decision:** `jarvis.notes.Notes` alone knows the paths, headings, reply grammar, checks, atomic
writes and skills history of the memory folder; `app` builds it once. `Intentions.hold` stores a
reminder for the tool and the reflector, and reads its time before closing the one a thread held.
The reflector reads held reminders in the configured zone, the zone its own are read in.

**Why:** A file's format changes in one place, and a reminder the reflector writes with a date that
does not exist leaves the held one open.

**Assumptions:** The files, their format and the reflector's prompt are unchanged, byte for byte
(`tests/reflector/test_characterisation.py`). **(that record left with D-593)**

## D-595 Jarvis thinks how the two of them work together through, in interpretations
**Status:** accepted, 2026-12-29, Denis and the orchestrator; experimental, Denis's voice test is
pending.
**Amends:** D-587, D-594.
**Decision:** With `experimental.interpretation.enabled` (off as shipped; off leaves no tool, prompt
text or task) a run at 22:00, or when he asks, takes a memory pass, lets one Opus session pick the
subjects and gives each a fresh Opus session that writes one interpretation, `max_running` at once. The
finder hands a subject on with a tool call and code opens the session. He starts a run, stops
it and reads how far it is with a tool each; a stopped run counts as unfinished. Sessions read; each changes
only its own interpretation. Interpretations lie under `memory/interpretations/` in `open/` (something is still his to
say), `ready/` or `closed/`, and each file is copied to `versions/` before a write replaces or
moves it; `Notes` owns them and `recall_thread` returns
them. An interpretation is one file that says when it was written, and a session reads it as it stands,
so whatever he wrote into it is there to read; code tells none of his words from the model's
(owner's ruling). A night has news when he has said something since the last finished run. An
interpretation he closes while it is being written stays closed. One name is one interpretation. Subjects whose sessions failed are told to the
next finder, and a run whose sessions all failed counts as unfinished. One run at a time; a night
Jarvis or the Mac is off or asleep is skipped, and shutdown starts
none. The end of a run is an ordinary `Notice`; System 1's prompt has him keep it while the owner
sleeps, works or talks. The finder runs at high effort and reads the record with
`read_conversation`, which takes `only_his_words` to page his turns alone across weeks; each
interpreter runs at medium effort. A session's cap is `budget_usd`, 15 USD as shipped, several
times what a session took. The owner chose the name on 2026-12-29, since a thread holds what he said and an
interpretation what Jarvis made of it.
**Why:** Denis wants what Jarvis made of their work thought further than a turn allows, and talked
over as Jarvis's own thoughts. A model that launched the interpreters as its sub-agents would hand
them its own context. Quiet at night is his judgement of his surroundings, so no mechanism serves
it (owner's ruling).
**Dropped:** an `overnight` kind of notice; catching up a missed night; copies of conversations for
the sessions to read.

