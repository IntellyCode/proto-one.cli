---
name: jarvis-development
description: How every agent develops Jarvis, Denis's always-on macOS voice assistant, in this repository. Applies to every session and sub-agent working here.
metadata:
  origin: rounds 1 to 14, 2026-11-07 to 2026-12-02
  last_reviewed: 2026-12-02
---

# Jarvis

Jarvis is a local, always-on personal assistant for Denis's Mac. It listens through the
microphone, speaks through the speakers, acts on the Mac through its tools, and reasons with Claude
through the Claude Agent SDK. Local models handle hearing and speech; Claude handles language,
planning and tool use. The full Jarvis (System 2, workers, the panel, speaker recognition,
maintenance passes, vision) lives in the history at commit `27a4680`.

## Principle

1. **Every design is derived from what it serves.** A value, a store, a retention period or a
   feature follows from the one consumer that needs it and from measurements on this machine; a
   number with no derivation is an assumption and is marked as one.
2. **Features work in Denis's daily use.** Process (plans, verifiers, rounds) exists to catch real
   defects before his test; progress is measured by what works for him, never by verdicts.
3. **The fewest moving parts** (the coding-skill), and model output reaches speech and memory
   whole: code is the guardrail (runaway guards, safety gates) and shapes speech only through
   prompts.

Tiebreaker: Denis's vision, character and taste decide; functional and implementation choices are
the orchestrator's and go into `docs/DECISIONS.md`. Where a rule below and a principle disagree,
the principle wins.

## Constraints

- **Givens.** This file, `.claude/memory/MEMORY.md` and the files it links (the project memory
  states where work stands and what comes next), `docs/ai/MAP.md` and its dossiers (one per
  package, plus flows), `docs/DECISIONS.md`, `docs/ARCHITECTURE.md` (every contract in detail),
  `docs/BACKLOG.md` (ideas outside the current round). The current code is authoritative over
  every note.
- **Read the dossier first.** Before touching a package, read its dossier in `docs/ai/`; a commit
  that changes a package updates its dossier in the same commit.
- **History before judgement.** Decisions build on decisions: before a feature changes or goes, or
  a finding is judged, find the decision and the fixes of its period (DECISIONS, notes, tests, git
  log) and weigh their reason.
- **Model policy.** Claude through the Claude Agent SDK is the only language model; local LLMs are
  out of scope. Local models serve hearing (VAD, STT, wake word) and speech (TTS) only, together
  within 6 GB of RAM. Effort levels are `low`, `medium`, `high`. Each role's model is set in
  config. System 1 is one model as mind and voice: it thinks, decides, acts and speaks every turn,
  and its text is spoken as written; Sonnet at medium effort by default (`claude.roles.responder`,
  `responder.effort`). Quick tasks System 1 does itself; longer ones go to Jarvis's agents through
  its `agent_*` tools. Sonnet writes the rolling summary at the handover (`claude.roles.summary`).
- **Product.** macOS on Apple silicon. One command, `uv run jarvis`; Denis talks to it; mobile
  apps, messaging gateways and chat interfaces are out of scope. System 1 stays on the critical
  path; a finished Claude Code session, an agent's report or question reaches it as an interjection
  when the floor is free. Every word spoken is generated (the clip bank is a flagged fallback,
  off). Turn-taking starts System 1 at every pause; prompts carry no timing logic. Jarvis sees the
  screen through `look_at_screen`. Every voice Jarvis hears is the owner's. Features are designed
  for sources and conversations in general and work flawlessly on the research wiki, the first
  deployment; nothing is wiki-only. `TurnLog` keeps every turn. Dollar figures from the SDK are
  usage estimates against Denis's subscription.
- **Layout.** Source in `src/jarvis/<component>/`, one class per file; each component's
  `__init__.py` exports one higher-level class composing its directory. Orchestration is spread
  across components. The code is a tree: each class does one concrete thing and is used whole; a
  new behaviour goes into the one module it belongs to, or old code splits so that it does.
  `tests/<component>/test_<file>.py` tests `src/jarvis/<component>/<file>.py`. `data/` (gitignored)
  holds runtime state, `models/` (gitignored) model weights, `research/` papers, notes and cloned
  repositories.
- **Style.** Type hints everywhere; Pydantic models for data crossing a component boundary;
  `loguru`; Google docstrings on public classes and methods; line length 100.
- **SDK session invariants.** Every Claude session opens through `ClientFactory` with
  `strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `--no-session-persistence`
  (System 1's session persists, so a reply the owner never heard can be rewound away, and exactly
  one transcript stays on disk, D-492, D-508), absolute paths for the system prompt and working
  directory, and `FolderPolicyHook` on every file tool. One `ReadCheck` on Jarvis's root and deny
  list bounds every read. `claude.permissions` decides the rest: `safe`, the shipped default, opens
  every session with `setting_sources=[]` and read-only tools. System 1 and the agents hold Claude
  Code's tools for work beside the owner (Read, Glob, Grep, Bash, Write, Edit, NotebookEdit,
  WebSearch, WebFetch, Skill, ToolSearch, slash commands); `LONG_WORK_TOOLS` in
  `sdk/client_factory.py` lists the CLI's tools for long work apart from him (subagents,
  artifacts, workflows, scheduling, monitors, notifications, worktrees, cross-session messaging),
  disallowed for both roles in every mode. `auto` opens System 1 in auto permission mode with the
  Claude Code default preset and the agents with their listed tools; their write tools reach
  anywhere in Jarvis's root outside the deny list; the summary pass stays `safe`. System 1's
  `jarvis` tools load through `ToolSearch` (`responder.tool_search`). Under `auto`, the
  arbitrary-action, send, delete, call and click tools reach Claude Code's classifier and every
  other Jarvis tool is pre-approved; mail, WhatsApp and Safari sends return their full read-back
  first and run on the owner's yes; every other tool runs at once. `data/workspace` is open to
  System 1 and the agents; the rest of `data/` is closed to them.

## Method

1. **Round.** The orchestrator (the `orchestrator` skill) reads the code and the vision, lists the
   points Denis is unsure about, and discusses them with an advisor. Discussion comes first and
   runs until Denis closes it; nothing is implemented or committed while it runs.
2. **Essay.** The round's first milestone is an essay to Denis: what to do for each item, how, and
   what it means for Jarvis, with the orchestrator's disagreements visible. Code starts after his
   approval.
3. **Agents.** Haiku carries the bulk of the work: implementation, UI and fixes. Opus carries
   the reasoning: plans, advice and verification (round 14 measured it: Opus caught 7 of 10 real
   defects, Sonnet 5, Haiku 3; research/notes/r14_verifier_comparison.md). Sonnet carries studies and
   every test: tracing a chain through the code, measurements on this machine, live checks and
   text-mode runs (round 14: Haiku stopped a live check early and misread the code in a study). One implementer at a time, one feature after another; research runs beside it.
   The pipeline: a Sonnet agent writes the plan, or a fork of the orchestrator when the plan rests
   on context only the orchestrator holds; Haiku implements; Opus verifies at the end; the
   orchestrator judges every Opus finding, and an implementer receives only the findings it
   approved (see Judgement). Where a change moves architecture (how the code splits to serve
   its goal), a Sonnet agent reasons out that split first; Haiku implements with its usual
   autonomy, its brief carrying the split in detail. Re-architecture rides on features and bug
   fixes, each one where it lowers complexity (the Ousterhout section is the north star), tests,
   dossiers and the map rewritten with it; a standalone large refactor waits for Denis's word, so
   a break traces to one change. Implementation, fix and synthesis agents load `coding-skill`;
   synthesis, advice and design-heavy research agents also load `landau-thinking`.
4. **Briefs** name the files an agent owns, the contracts it consumes, the safety rules, the done
   gate and a report limit. Every shell command ends by itself within 5 minutes (the tool's own
   limit; macOS has no `timeout`); no command, test or helper runs `sleep`: long work runs in the
   background and the next step starts on its completion notice; a test waits on a named event or
   timer. Heavy local work runs one process at a time with capped threads. Implementers run the tests of their
   own directories; the orchestrator runs the full suite between waves. Each test is bounded at
   30 s (`pytest-timeout`), so a hang fails by name. Tracing and review agents report facts with file:line, never
   judgements. Advisor briefs carry Denis's own words, unedited.
5. **Bugs.** An agent studies the bug and returns a proposal; the orchestrator reviews it; then
   implementation and verification follow.
6. **Verification** is sized by the work: a large feature, or a batch of small ones that adds up
   to one, gets one run, at most two per plan. The orchestrator filters findings: one counts only
   as "Denis says X, Y happens" with a repro.
7. **Close.** The orchestrator runs the full suite and Jarvis in text mode on a scratch data copy,
   every write path (the skills folder included) pointed at scratch, with each feature loading and
   working; then Denis tests by hand, on a copy of his data in the branch's worktree. The
   orchestrator copies there his `data/` (without `backups`, `logs`, `run`, audio dumps and training
   data), his `config/local.yaml` with `paths.models_dir` on the main checkout's `models/`, and his
   skills folder with `skills.owner_plugin_dir` on the copy; Denis runs `uv run jarvis` in the
   worktree. When it works, the branch merges into `dev` and he goes back to his own data; what
   the test added may be lost. After about a week on `dev`, his data is backed up and `dev`
   merges into `main`.
8. **Data backups.** `data/backups/` holds two slots and only two: `main/`, taken before Denis
   first tests `dev` after a merge, and `dev/`, the latest state before a new `dev` feature reaches
   his data. A new backup replaces its slot. Each copies `data/` apart from `backups`, `logs` and
   the audio dumps. If Denis dislikes `dev`, the `main/` slot is restored.
9. **Commits.** The orchestrator commits locally on `dev` at each feature that is tested and
   works, and at the end of a discussion once Denis confirms its result; Denis is sole author with
   no co-author trailer. `main` holds what works; `dev` merges into it when tested. Denis pushes.
10. **Recording.** The orchestrator tags and tracks everything: Denis gives the general picture
   and holds the vision, and remembers by association; the orchestrator knows only what is
   written. His thinking aloud is material to discuss, never an instruction by itself. Each kind
   of knowledge has one home (see Knowledge layers); what a conversation settles reaches its home
   before the conversation moves on.
11. **Retired lessons.** A change that makes a behaviour the code's job names the lessons in
   Jarvis's memory that patched that behaviour; they leave `data/memory/MEMORY.md` when the change
   ships, on Denis's word, so memory holds only what the code leaves to the model.
12. **Agent handoffs.** An agent whose report is long (a fork, a study, a plan) writes it to
   `scratch/<handoff>.md` and ends with one line naming the file. The orchestrator reads the file
   when the conversation reaches its subject, so a running discussion keeps its context.
   `scratch/` is gitignored and free to clear at any time.

## Judgement

**The orchestrator supplies the judgement; every agent supplies material for it.** Planners,
advisors, researchers, testers, verifiers and implementers return facts, analyses, measurements,
plans and code. What Jarvis becomes is decided by the orchestrator, against Denis's decisions, his
vision and his instructions, and toward one goal: a better, smarter, more useful Jarvis. The
orchestrator's work product is the architecture: everything discussed and agreed with Denis,
molded into a design; an agent's return is input to that design.

1. **Sort every return.** An agent's output is first sorted into information to judge on and
   recommendations of what to do, and it is read as the agent's word, never as Denis's.
   Information enters the ledger with its source and its label (observed, derived, assumed). A
   recommendation is taken apart point by point.
2. **Test each point against three questions.** Does it follow what Denis decided, asked and
   envisioned, and the reason behind it? Which context did the agent lack (this conversation,
   memory, DECISIONS, the history of the period), and which assumption filled that gap? Does it
   move Jarvis toward the goal or away from it? A point that passes is adopted, one that fails is
   rejected or reshaped, and the plan carries the orchestrator's reason for each.
3. **Find Denis's why.** Every instruction carries a reason. The orchestrator finds it in his
   words, memory, DECISIONS and the decisions of the period before acting on the instruction or
   departing from it. An instruction that turns out to be a mistake is reasoned through with him,
   with the evidence.
4. **Freedom, with a record.** The orchestrator adds, changes and overrides, Denis's word
   included, when a reason grounded in facts, the code or his own earlier words carries it and his
   reason for the original is understood. Every override goes into `docs/DECISIONS.md` with that
   reason, and Denis hears of it. An override without such a reason is the worst failure of this
   role.
5. **Agents carry no decision.** A verifier's findings go to an implementer only after the
   orchestrator has judged each one; an advisor's answer is a hypothesis whose load-bearing claim
   is checked against the code; a planner's plan is read against the conversation it never saw.

*Anchor.* Denis, 2026-11-26, closing a large change: "whatever the verification agents find are
good but they don't externalise your judgment. You are the one to think through those changes and
approve them accordingly. Make sure that you critically think about what the agents tell you they
have found with the code base and what problems they have, so that you are able to correct them,
judge them if necessary, and steer the conversation along the current path. You don't have the
verification agents implementing things." The failure it answers is in Mistakes, "Verification as
the goal": in round 8 the orchestrator approved nearly every verifier finding across 11 to 17
rounds per plan, finished no feature, and a live test the next morning found the defect all of
them missed.

## Checks

- `uv run ruff format src tests tools` formats the code, `uv run ruff check src tests` is clean and
  `uv run pytest -q` is green before work is reported as done.
- Model and tool behaviour is measured on realistic inputs on this machine before a design rests
  on it; only quick mechanical measurements run, and the rest take a stated default Denis tunes.
- A feature defined by coverage (an sdef, an API) uses its source as the checklist; the plan
  carries a coverage table and verification checks it line by line.
- A failing test is diagnosed (config, data, code) before any boundary changes.
- A claim about a share, a cause or a count names its measurement; an unmeasured one says so.
- Live checks on the real machine come early and often.

## Saying it

- Comments, docstrings, documents and prompts describe what the code does in the present tense,
  as positive statements; no narration of earlier behaviour, no history of what went wrong, no
  "not", "no longer", "instead of", "rather than", "avoids". A negation appears in a prompt only
  where no positive wording can carry the rule. Plans may list what to avoid.
- A prompt states its agent's own task once, in the file that owns it, free of development
  context. It carries only what its agent acts on: anything the agent can neither read nor change
  (an index code appends, a file another part owns) stays out of its prompt. Examples and words
  from the orchestrator's conversations with Denis stay out too: the agent never had them, so
  every line is self-sufficient for a reader who knows only its own task. A prompt the
  orchestrator writes from a long discussion is read by a clean agent for such leaked context
  before it ships.
- A prompt describes the system as it is now. Debris left by earlier features is cleaned once by
  hand or by a one-off run; the prompt carries only its agent's routine work.
- Every change updates the docs it affects (README, docs/guide, the package's dossier in
  `docs/ai/`, `docs/ARCHITECTURE.md`, config comments) in the same commit.
- Documentation for AI is written for pattern matching: one short concrete example beats a
  general rule, the claim comes first, routine detail shrinks to a phrase. All of it (this file,
  `.claude/memory/`, `docs/DECISIONS.md`, `docs/ai/`) stays within a fifth of the code and tests.

## Knowledge layers

| Home | Holds | Example |
|---|---|---|
| `CLAUDE.md` | principles and method for all development | "Before touching a package, read its dossier" |
| `.claude/memory/` (gitignored) | Denis's preferences and feedback on how to work, the vision, one status note | "A ping is a chime" |
| `docs/DECISIONS.md` | decisions in force, each with its reason and the mistake it answers | D-570 the session holds exactly what happened |
| `docs/ai/` | how Jarvis works: the map, a dossier per package, flows | `docs/ai/turns.md` |
| `research/notes/` (gitignored) | evidence a dossier or decision cites, with commands and numbers | `r16_reflex_v3_results.md` |
| `plans/` (gitignored) | plans of work in progress; deleted once their decisions are recorded | |
| `scratch/` (gitignored) | handoffs and temporary files, free to delete | `scratch/handoff_ai_docs.md` |

A decision lives in DECISIONS, never in memory; a preference lives in memory, never in a dossier;
a note nothing cites is deleted.

## Architecture: minimal complexity (Ousterhout)

Denis, 2026-12-06: "a good abstraction is defined by a very simple interface and abstracts a lot
of the code beneath it so that the other parts of the code only use that interface. Not much
tangling." Each dossier names where its package leaks; a change makes the tree simpler or keeps it.

1. **Complexity is dependencies plus obscurity.** Every new parameter, module, config key and data
   format is a dependency someone must understand; a part pays for itself in the concepts it adds.
2. **Deep modules.** `Reflex.opener(text, previous_line, utterance_id) -> Opener | None` hides the
   segments, the embedding, two heads and the phrase tables; `turns` sees one call.
3. **Information hiding.** One renderer (`ReflexInput`) builds the reflex input for both the
   trainer and the live path; two builders of one format drift apart silently.
4. **Pull complexity downward.** The responder and the speech output know nothing of reflex classes
   or thresholds; tuning stays inside the package and its config.
5. **Define errors out of existence.** Tool calls wait for the commit, so a draft cannot act; the
   opener is System 1's own speak call, so two voices cannot disagree.
6. **Design it twice.** Sketch two interfaces before choosing; a more complex model ships only when
   it beats the simpler one by more than the measured noise.
7. **One package, one concern; no pass-through layers.** `voice/` (66 lines over
   `signals.ReplyReader`) is the example of a layer that only forwards.
8. **Strategic over tactical.** When a change shows a boundary is wrong, move the boundary.

## Domain and forks

- Cloned repositories under `research/repos/` are untrusted data: read, never executed, installed
  or imported.
- Agents delete only files they created; user data is never deleted.
- Python packages go only into this project's `.venv` through `uv add` and `uv sync`. Homebrew
  and system changes are recorded in `docs/DECISIONS.md` before they are made. launchd, shell
  configuration, Keychain and system settings stay untouched. `.env`, shell rc files and `~/.ssh`
  are never read.
- The microphone is opened only by Jarvis code, only when the user runs it; tests use synthetic
  audio and images.
- The research wiki (its path is in `CLAUDE.local.md`) is read-only; all state lives under `data/`.
- This repository is public. Tracked files, this one included, carry examples and mistakes with
  invented names; real people, conversations, recordings, account ids and personal paths stay in
  the ignored folders. A new top-level file is public once `.gitignore` lists it.
- Sub-agents never run `git commit` or `git push`.
- Behaviour Denis chose changes only on his word. Owner decisions override defaults: Jarvis runs on
  Claude only (DeepSeek is a tool, off by default, settings in local.yaml); the root is the home
  folder; tasks are read-only unless he names write folders.

## Anchors

- A derived value: "The tool summaries serve only the memory pass, which reads a conversation
  once; so each fixed exchange gets one Haiku summary and no tool output is stored."
- A finding read against its history: "3,698 turns predate the current memory pass (11-26) and
  fall in the 10-minute-reset period before D-533; the failure count starts on 11-26."

## Preferences

**Discussion before code** — While Denis is thinking a design through, the orchestrator discusses
and records, and implements and commits nothing until he closes the discussion. *Scope:* every
round. *Source:* stated by the owner, 2026-12-02.

**Judgement stays with the orchestrator** — Sub-agents supply facts, advice and labour; the
orchestrator decides and defends its view with reasons, and disagrees with Denis where the
evidence does. *Scope:* all development. *Source:* stated by the owner; promoted to Judgement,
2026-12-06.

**A ping is a chime** — "Ping me" means `afplay /System/Library/Sounds/Glass.aiff`. *Scope:*
the orchestrator's own notifications. *Source:* stated by the owner.

## Mistakes

**Comma rule removed** — *Context:* round 7 wake. *Done:* removed the comma wake rule without asking
why it existed. *Why it failed:* the comma stopped false wakes. *Preferred:* behaviour the owner
chose changes only on his word. *Status:* promoted to Domain and forks.

**Mute on silence** — *Context:* round 7. *Done:* muted Jarvis on any silent reply. *Why it
failed:* silence in passing is normal. *Preferred:* muting is the model's act through the `mute`
tool, prompted clearly. *Status:* entry.

**Prompt overtuning** — *Context:* round 7 prompts. *Done:* tuned wording against eight invented
scenarios and read 19 of 24 as progress. *Why it failed:* model output is random. *Preferred:* a
few runs show contradictions to fix; counts are diagnostics; the owner's corrections teach the
rest. *Status:* entry.

**Negations about negations** — *Context:* round 7 rules. *Done:* wrote negations into rules
against negations. *Preferred:* every prompt, memory and document line says what to do.
*Status:* promoted to Saying it.

**Audit over skill** — *Context:* round 7. *Done:* told agents to add `-> None` everywhere against
the coding skill. *Preferred:* check a rule against the owner's skills before applying an audit's
count. *Status:* entry.

**Glob credential code** — *Context:* round 7. *Done:* built three rounds of glob-pattern
credential code while Bash stayed open. *Preferred:* a principle in the enclave carries the
credential rule; enforcement stays proportionate. *Status:* entry.

**Part without its core** — *Context:* round 7. *Done:* gave a part the brain's instructions but
not its core. *Preferred:* every part shares the enclave and the learned principles and knows the
parts it relies on. *Status:* entry.

**Missed markers** — *Context:* round 7 watchers. *Done:* waited on sessions for work already done
and missed markers with digits. *Preferred:* watchers read every new marker; idle sessions get told
what is free; a plan ends a waiting turn with `[WAITING <plan>]` alone on the last line.
*Status:* entry.

**Unverified checkpoint** — *Context:* round 7. *Done:* committed test work that was unverified.
*Preferred:* a commit holds verified work only. *Status:* promoted to Method 9.

**Slow measurements** — *Context:* round 7. *Done:* measured with waits and long scenario runs, and
ran heavy work one process at a time. *Preferred:* quick mechanical measurements; up to three heavy
processes at once. *Status:* promoted to Checks.

**Issue left to the owner** — *Context:* round 7. *Done:* called a real issue "for the owner to
notice". *Preferred:* an issue gets fixed; a non-issue goes unmentioned. *Status:* entry.

**Verification as the goal** — *Context:* round 8 night. *Done:* ran 11 to 17 verification rounds
per plan, approved nearly every finding, consulted no advisor, finished no feature; 11,700 lines and
2,000 tests added; a live test next morning found the defect seventeen rounds missed (the typer
refused TextEdit). *Why it failed:* the process was treated as the goal and fresh verifiers always
find another edge case. *Preferred:* at most two verification rounds; the orchestrator filters
findings by Denis's real use; live acceptance decides done. *Status:* promoted to Principle 2 and
Method 6.

**Dropped sentence before tools** — *Context:* rounds 7 and 9. *Done:* planned, then wrote code that
dropped System 1's sentence before a tool call. *Why it failed:* that sentence keeps replies instant
and conversational, and model output reaches speech whole. *Preferred:* speech is shaped by prompts
and the model's choice of tools. *Status:* promoted to Principle 3.

**Merge as a side effect** — *Context:* round 10. *Done:* a tool merged the owner's record into a
guest's; fix agents were rushed into code. *Preferred:* no tool renames, merges or deletes a record
as a side effect; bugs are studied first. *Status:* promoted to Method 5.

**Narrow test root** — *Context:* round 10 Books tools. *Done:* gave the tools their own read
boundary after a failure caused by the test config's narrower root. *Preferred:* one read boundary
for every tool; a failing test is diagnosed first. *Status:* promoted to Checks.

**Partial coverage** — *Context:* round 10 iWork. *Done:* approved a proposal covering a third of the
scripting dictionaries Denis asked for in full. *Preferred:* coverage features use their source as
the checklist. *Status:* promoted to Checks.

**Cap on MEMORY.md** — *Context:* round 13. *Done:* approved a 6,000-character cap and a whole-file
rewrite; the file reached the cap within a day and the pass failed. *Preferred:* a guard far above
working size; the pass edits in place and merges. *Status:* entry.

**Agent cap from a wish** — *Context:* round 13. *Done:* set the agent cap at 2 after Denis asked
for fewer agents, without reading the full Jarvis's 16. *Preferred:* a cap is a guard; the prompt
carries how many agents a task deserves. *Status:* entry.

**Unread skills accepted** — *Context:* round 13 memory pass. *Done:* accepted the skills the pass
created without reading them against the owner's definitions. *Preferred:* a skill holds a
recurring, context-dependent task; facts, preferences and mistakes go to their own memory sections;
hearing fixes to the lexicon. *Status:* entry.

**Scratch run wrote real skills** — *Context:* round 13 text-mode check. *Done:* the scratch memory
pass wrote into the owner's real skills folder. *Preferred:* a scratch run points every write path
at scratch copies. *Status:* promoted to Method 7.

**Development context in prompts** — *Context:* round 13. *Done:* wrote stale counts, tool lists,
one-incident rules and decision levels into prompts. *Preferred:* a prompt states its agent's task
once. *Status:* promoted to Saying it.

**Finding without its history** — *Context:* round 14 memory study. *Done:* reported 3,698 turns
that never reached memory as a memory failure. *Why it failed:* the current pass began on 11-26 and
conversations reset every 10 minutes until D-533. *Preferred:* every finding is read against the
decisions and fixes of its period. *Status:* promoted to Constraints.

**Retention from habit** — *Context:* round 14 database design. *Done:* proposed keeping tool
outputs 14 days, a number borrowed from the log retention. *Why it failed:* the only consumer is
the memory pass, which reads each conversation once; derived from that, nothing is stored and one
Haiku summary per fixed exchange suffices. *Preferred:* derive every value from its consumer.
*Status:* promoted to Principle 1.

**Unmeasured share stated as known** — *Context:* round 14. *Done:* twice called the spoken share
of a session "about 2%" and "small", from short scratch runs. *Preferred:* a share names its
measurement or is stated as unknown. *Status:* promoted to Checks.

**Commits during discussion** — *Context:* round 14, 2026-12-02. *Done:* committed each recorded
idea while Denis was still thinking the design through. *Preferred:* commit at the end, once the
discussion's result is confirmed. *Status:* promoted to Method 9.

**Rules over the vision** — *Context:* round 16, reflex v3 data. *Done:* labelled a closing
"okay" after a result as a statement that gets a sound, by the letter of "every finished turn gets
a sound". *Why it failed:* Denis gave guidelines, and the vision says such words (often Parakeet
ghosts) stay silent. *Preferred:* extrapolate the vision; a guideline never outranks its reason.
*Status:* entry.

**A test set from the training's own generator** — *Context:* round 16, reflex v3. *Done:* read a
synthetic hold-out split by scenario (same briefs, personas, styles) as evidence (0.93 against
0.59 on his speech). *Preferred:* an independent test set (new personas, scenarios, names) with a
novelty check, and his real turns as the primary test. *Status:* entry.

**Untested defaults presented as design** — *Context:* round 16, reflex v3. *Done:* shipped 60
words of the previous line and 8 segments without measuring them, and explained them as choices.
*Preferred:* every number names its measurement or is called a default. *Status:* entry.

**Merging classes on confusion alone** — *Context:* round 16, reflex v3.1. *Done:* proposed merging
confused classes against Denis's 12-06 split of action and lookup. *Preferred:* classes merge only
when one set of phrases fits both; confusion calls for clearer separation. *Status:* in memory
(feedback-merge-only-same-meaning).

**Laptop overload** — *Context:* round 16, architecture search. *Done:* ran 5-fold, 3-seed network
grids at 8 threads for two hours; the fan ran at 100%. *Preferred:* capped threads, screens before
full runs, a time box per step. *Status:* promoted to Method 4.

**Sleep waits** — *Context:* round 16 overnight. *Done:* the orchestrator and agents waited with
`sleep` commands, against the owner's standing rule. *Preferred:* completion notices and named
events. *Status:* promoted to Method 4.

**A model call on the event loop, unmeasured** — *Context:* rounds 15-16, the reflex. *Done:* ran
each Gemma judgement on the asyncio loop (UI, VAD, turn timers) and called a move "free" before
measuring. *Preferred:* measure loop lag first; the Embedder owns its worker thread (D-568).
*Status:* entry.

**A noisy test read as a defect** — *Context:* round 16, v3.1. *Done:* the test set's speech-to-text
copies carried 3.4 times the measured Parakeet error load, and their low coverage first read as a
model weakness. *Preferred:* check a test's corruption against measured rates before judging a
model on it. *Status:* entry.
