# Finishing round 6: orchestration plan

This document is the complete brief for finishing round 6 of Jarvis. It is written so that an
orchestrator that has never seen this project can follow it step by step. Read it from top to
bottom before doing anything.

---

## 0. Your role

You are the **orchestrator**. You plan, you brief sub-agents, you check what they return, and you
report to Denis. You write code yourself only for a change confined to one file, and you say so
first ("This is a single-file change; I make it directly").

The work has **four steps** (section 4). After each step you **stop**, report to Denis in a few
short paragraphs, and wait until he writes that you may continue. Run **one sub-agent at a time**.
Denis decides what happens with every finding; you never fix verification findings on your own.

You never run `git commit`, `git push`, `git stash`, `git reset`, `git checkout` or
`git switch`. Denis commits.

---

## 0a. The vision: why this round exists

Jarvis is a local, always-on voice assistant that Denis talks to like a person across the table.
Until this round, two models shared every turn: a Sonnet "mind" decided what to say and a Haiku
"voice" reworded every sentence before it was spoken, plus a first line drafted before the mind had
decided anything. The room heard the same thing twice, lines the mind never meant, and promises the
mind then took back.

Round 6 makes Jarvis **one mind with two speeds**, the way a person thinks:

- **System 1, the quick self**, lives in the conversation. It hears Denis, answers within a breath,
  calls tools, starts work, and speaks. Every spoken word has one author, so nothing is said twice
  or contradicted. It is Haiku at medium effort by default; the model and the effort are config
  values.
- **System 2, the reflective self**, never speaks to anyone. It sees what System 1 saw and did,
  reasons about the room in depth (who is present, what they mean, what was promised, where the talk
  is going), and hands back only what matters, through one tool, `pass_thought`. A serious thought
  makes System 1 correct itself out loud at once ("actually..."); a side note quietly shapes System
  1's next answer. System 1 experiences these as its own background thoughts and never learns that a
  second agent exists.
- **Both selves learn from Denis.** System 1 through memory consolidation. System 2 from how Denis
  reacts to what System 1 said on its behalf, so it learns what "thinking deeper" means to him.

The goal of finishing the round: this design runs end to end, cleanly, inside the project's rules,
with every leftover of the old two-model voice gone, and with proof (tests, measurements, a live
check, two independent verifiers) that it does what the design says.

## 0b. How to think while doing this

- **The models decide; the code connects.** Whenever you or an agent is about to write code that
  looks at words (a list of phrases, a regular expression over sentences, a check of what a reply
  "contains"), stop: that judgement belongs to a model and its prompt. Code moves text, records
  facts, routes events and measures time.
- **Never limit a model.** No caps on reads, thoughts, tasks or turns. Sessions keep the Claude Code
  defaults. If a model loops, that is a bug to report, not a reason for a cap.
- **Trust nothing you have not checked.** An agent's report is a claim. Before you tell Denis
  something works, read the diff, run the command, and quote what it printed.
- **Compare like with like.** A number from one setup compared against a number from another setup
  is meaningless. Measurements run interleaved, in the same window, with the same prompt.
- **Small, finished steps.** One agent, one step, one report, then stop. A half-done step is worse
  than an unstarted one.
- **When something is a decision of vision, character or taste, ask Denis.** When it is a technical
  choice, decide, record it in `docs/DECISIONS.md`, and tell him.

## 0c. Mistakes from earlier rounds: what happened, why it is wrong, what to do

Every row happened in this project. Check each brief before sending it and each diff before
accepting it against this table. These are the most common ways the work goes wrong.

### Models and code

| # | What an agent did | Why it is wrong | What to do |
|---|---|---|---|
| 1 | Put caps on models: `reads_per_pass: 4`, `max_turns: 8`, thoughts per pass and per hour, tasks per conversation; made `max_turns` a required argument of `ClientFactory` | Limits the model's judgement for no measured reason; the SDK makes `max_turns` optional (`claude_agent_sdk/types.py`: `max_turns: int \| None = None`) and the Claude Code tools carry their own limits | Keep the Claude Code CLI defaults. The one changed default is System 1's request timeout and retry. Never add a limit on what a model may do |
| 2 | Judged language in code: a keyword list chose a turn's principles, regexes recognised praise and frustration, regexes dropped "task state" sentences from memories, a pattern list flagged "internal names" in replies | Code cannot know what words mean; lists miss and misfire; it is the model's job | Put the judgement into the prompt of the model that already reads the text. Code moves text and records facts |
| 3 | Cut model output: task results truncated to 300 characters in context; sentences dropped from memories | The model's text is the content; cutting it loses facts and breaks the next step | Pass model text whole. Size limits exist only as runaway guards at least ten times the normal size |
| 4 | Steered generation from code: a per-sentence check compared the voice's wording with the mind's and re-asked it | Code second-guessing a model's wording; it also let an inversion through ("I've noted it" spoken as "I haven't noted it") | Shape output through the prompt only |
| 5 | Kept old defaults nobody questioned (`max_turns` since round 1, no decision entry, no measurement) | An unmeasured safeguard is a guess | Every non-default setting has a reason in `docs/DECISIONS.md` and a measurement, or it goes |
| 6 | Left tests asserting removed behaviour failing "on purpose" | A red suite hides real failures | Update or delete tests together with the behaviour they test |
| 7 | An interjection path spoke `<\|nothing\|>` as text and recorded a turn for silence | Control tokens reach speech | Every model reply goes through the `ReplyReader`; a turn is recorded only when words were spoken |
| 8 | The UI subscribed to status events after the systems had already published them, so it hung on the loading screen | Event order across startup was assumed | Read the current state at subscribe time (`JarvisTui._seed_systems()`), then follow events |
| 9 | The reload file was deleted before it was parsed, so an older format crashed the new process | Destructive step before validation | Validate inside a guard; on failure log, remove the file and start normally |

### Prompts

| # | What an agent did | Why it is wrong | What to do |
|---|---|---|---|
| 10 | Wrote "don't", "never", "avoid" rules | Models follow positive instructions better; negations name the unwanted thing | State what to do. A negation only where no positive wording works, then add the line to `REVIEWED` in `tests/personality/test_prompt_phrasing.py` with a reason |
| 11 | Put real names (Denis, Maya) into prompts | Prompts are general; real names leak and bias | `{owner}` for the owner, invented names (Maya, Alex) in examples |
| 12 | Wrote "4-6 words" or code that released the first clause after 4 words | Wording by numbers and code | "The first sentence of an answer is a short one, so your voice starts at once" |
| 13 | Gave examples the model copied word for word ("Morning!", "Ahoy!" appeared in unrelated greetings; tests used the prompt's own example sentences) | Examples leak; a test on the prompt's own examples proves nothing | Say "these examples show the flow, and the words are yours"; use topics Denis rarely talks about; test with inputs different from the examples |
| 14 | Told System 1 about "the voice" as a separate part, so it said "the voice's wording" aloud | Breaks the one-Jarvis framing | System 1 speaks as one Jarvis; System 2's items arrive as its own background thoughts |

### Measuring and reporting

| # | What an agent did | Why it is wrong | What to do |
|---|---|---|---|
| 15 | Built judged benchmarks on Denis's own logs when research was asked for, and presented a table of incomparable latencies (a context-free first line against full-context answers), with a "dropped" column for single-model setups | Misleading numbers; the logs are themselves AI-produced; judges disagreed tenfold | Do the research asked for. Measure only what the plan names, interleaved in one window, same prompt, and state what the number shows and what it does not |
| 16 | Passed agent reports to Denis unverified | Errors reach him as facts | Read the diff, run the command, quote the output, then report |
| 17 | Claimed facts without evidence ("thinking off makes it faster") | Several such claims were wrong (thinking cannot be switched off in this CLI; the summarized thinking display costs 1-2 s) | Every claim carries `file:line`, a quoted doc, or a command and its output |
| 18 | Wrote scripts without a time limit; one waited 20 minutes for a result that never came | Hangs block everything | `asyncio.wait_for(..., 60)` on every awaited model call; the macOS shell has no `timeout` command |
| 19 | Ran six model-loading probes in parallel and overloaded the Mac | Denis had to kill processes by hand | One model-loading process at a time; check `ps` at the end |
| 20 | Used `sqlite3 -uri` (unsupported here) | Wasted calls | Open the database read-only from Python: `sqlite3.connect('file:data/jarvis.db?mode=ro', uri=True)` |

### Working rules

| # | What an agent did | Why it is wrong | What to do |
|---|---|---|---|
| 21 | Edited files with heredocs, `sed` and Python one-liners | Unreviewable, error-prone edits | Read, Edit and Write only |
| 22 | Stashed the whole working tree to compare a test run | Risks losing uncommitted work of everyone | Never `git stash`, `reset`, `checkout` or `switch`; compare in a scratch copy |
| 23 | Ran the full test suite in every agent, or reran it ritually | Slow and noisy | Agents run their own tests; the orchestrator runs the full suite once in step 4 |
| 24 | Added things nobody asked for (a reconnect loop, a "consult" tool, a Haiku "mm" filler) | Scope creep; each had to be argued away | Build what the plan says; propose extras to Denis as questions |
| 25 | Treated Denis's thinking-aloud as instructions | He thinks in messages; not every idea is an order | Act on clear instructions; ask when a message is a thought |
| 26 | Wrote comments with history and negations ("no longer uses the Haiku voice") | Breaks the documentation voice | Present tense, what the code does now (section 2.5) |
| 27 | Edited `config/local.yaml` or files under `data/` | Denis's own settings and data | Never touch them |

---

## 1. Read before anything else

Read these files completely, in this order. They are the project's rules and its current state.

1. `CLAUDE.md` (project rules: layout, style, documentation voice, prompt rules, model policy,
   safety rules).
2. `.claude/memory/MEMORY.md` and every file it links, in particular:
   - `.claude/memory/project-jarvis-round6.md` (the vision and every decision of this round),
   - `.claude/memory/feedback-positive-prompts.md`,
   - `.claude/memory/feedback-no-real-names-in-prompts.md`,
   - `.claude/memory/feedback-caps-are-guards.md`,
   - `.claude/memory/feedback-test-once.md`,
   - `.claude/memory/feedback-thoughts-not-instructions.md`,
   - `.claude/memory/feedback-jarvis-safety.md`.
3. `docs/PLAN_ROUND6.md` (the round's design; sections 3, 4, 5 and 7 matter most).
4. `docs/CODEBASE.md` and `docs/ARCHITECTURE.md` (how the code is organised).
5. `research/BOARD.md`, section "Round 6 build" (handoffs between the agents that built waves 1-3).
6. `research/notes/system1_design.md`, `system2_role.md`, `system2_pace.md`,
   `system2_learning.md`, `system2_measure.md`, `model_latency_2026-11-12.md`.
7. `config/prompts/PARADIGM.md`, `config/prompts/responder.md`, `config/prompts/reflect.md`.

---

## 2. Denis's rules and preferences (all of them apply to every agent)

### 2.1 Safety

- Never read `.env`, shell rc files (`.zshrc`, `.bashrc`, ...) or `~/.ssh`, with any tool.
- Never edit `config/local.yaml`; Denis edits it by hand.
- Never delete or modify user data: `data/` belongs to the running app. Tests use temporary
  databases. Agents delete only files they created or files this plan names for deletion.
- Never start the real app (`uv run jarvis`): it opens the microphone. Step 2 lists the one
  exception, run together with Denis.
- Cloned repositories under `research/repos/` are read, never executed or imported.
- The research wiki (path in `CLAUDE.md`) is read-only.
- No commits, no pushes, no branch changes.

### 2.2 How models and code divide the work

- **Judging language belongs to the models.** Code never decides what words mean: no keyword
  lists, no regular expressions of phrases, no word tuples that classify or judge text. A model
  reads the text and judges it, guided by its prompt.
- **Model output reaches speech and memory whole.** Code never cuts, filters, truncates or rewrites
  what a model wrote. Code shapes output only through prompts and through runaway guards on counts
  and tokens (caps sized at least ten times the measured normal value).
- **Models are never limited in what they may do.** No caps on how many files a model reads, how
  many thoughts it passes, tasks it starts or turns it takes. Sessions keep the Claude Code CLI
  defaults wherever possible; the one changed default is System 1's request timeout and retry.
- **Wording is shaped by prompting**, never by numbers or code ("the first sentence of an answer is
  a short one", never "4-6 words").
- The only kept pattern list is `memory/injection_scan.py`: it is a security guard against injected
  instructions from untrusted sources, decided earlier by Denis.

### 2.3 Prompts

- Every rule a model reads is a positive statement of what to do.
- A negation ("not", "never", "don't", "avoid") appears only where no positive wording can carry
  the rule, and then the exact line is added to `REVIEWED` in
  `tests/personality/test_prompt_phrasing.py` with a one-line reason.
- No real names in prompts: use `{owner}` for the owner and invented names (Maya, Alex) in examples.
- Examples in prompts show the flow, not words to copy; use topics Denis rarely talks about.

### 2.4 Code structure (preserve it exactly)

- Source lives in `src/jarvis/<component>/`, **one class per file**.
- Each component's `__init__.py` exports a **single** higher-level class that composes the others.
- `tests/` mirrors `src/jarvis/`: `tests/<component>/test_<file>.py` tests
  `src/jarvis/<component>/<file>.py`.
- Type hints everywhere. Pydantic models for every piece of data crossing a component boundary
  (`src/jarvis/contracts/`). `loguru` for logging. Google-style docstrings on public classes and
  methods. Line length 100.
- Config values live in `config/jarvis.yaml` and the models in `src/jarvis/config/`.
- File edits go through the Read, Edit and Write tools. Never edit files with `sed`, `awk`, shell
  redirection (`>`, `>>`), heredocs or Python one-liners. (Several agents broke this rule in this
  round; check for it.)

### 2.5 Documentation voice (comments, docstrings, documents, commit-style text)

Write what the code **does now**, in the present tense, and stop. Never describe what it used to
do, what went wrong, or what it is not. These words are forbidden in comments, docstrings and
documents: *not, no longer, instead of, rather than, avoids, prevents, used to, would have,
otherwise*.

| Wrong | Right |
|---|---|
| `# No longer uses the Haiku voice` | `# Speaks System 1's sentences as written` |
| `"""Avoids repeating the first line."""` | `"""Speaks each sentence once, in order."""` |
| `# Removed keyword tagger; principles come from core now` | `# Principles arrive through [Core] and memory recall` |
| `# Don't truncate the worker result` | `# Puts the worker's full result into the context` |

A docstring states behaviour: what the method returns and what it changes. No history, no
reasons unless the reason is part of the behaviour.

### 2.6 Working with sub-agents

- Give every agent a **name**, the files it owns, the contracts it consumes, these rules, the done
  gate, and a report limit (about 250 words).
- Agents coordinate on `research/BOARD.md`: before editing a file, post `<name> claims <path>`;
  before editing a file another agent claimed, read its latest version first and post what you add.
- Agents run **only the tests for the files they changed** (`uv run pytest -q tests/<dirs>`) and
  `uv run ruff check` on their files. **Only the orchestrator runs the full suite**, once, in step 4.
- Every script that calls a model has a hard time limit (`asyncio.wait_for(..., 60)`) and a spend
  cap. Run at most one model-loading process at a time and leave none running (check with
  `ps -Ao pid,command | grep -E "jarvis|python"`).
- Reports state facts: what changed, with `file:line`, test commands and their output. Verification
  and tracing agents never say whether something is good or bad and never recommend; they state what
  the rule says and what the code says.
- Denis decides vision, character and taste. Functional and implementation choices are the
  orchestrator's, recorded in `docs/DECISIONS.md`.

---

## 3. Where the work stands

Round 6 builds Jarvis as **one mind with two speeds** (`docs/PLAN_ROUND6.md`):

- **System 1** (`src/jarvis/brain/`, Haiku at medium effort; model and effort in config) is mind and
  voice in one session. Its text is spoken as written (`src/jarvis/voice/voice.py`, `Voice.speak`).
  It starts its reply at the person's pause and holds it until the commit.
- **System 2** (`src/jarvis/reflection/`, Opus at medium effort) never speaks. It reads an
  incremental room log, reasons about the room with its own tools, and passes thoughts to System 1
  only through `pass_thought(level, text, grounds)`. A `[Second thought]` interrupts System 1 at
  once (interrupt, drain, then the thought as the next query) or rides with Denis's turn while he
  speaks; a `[Background thought]` queues, merges and rides with System 1's next turn. System 1
  receives both as its own background thoughts.
- System 2 learns from Denis's reactions through the lessons pipeline (`src/jarvis/lessons/`,
  `src/jarvis/reflection/calibration.py`).

Done and uncommitted on `main`: WP1-WP7 of `docs/PLAN_ROUND6.md` section 5, plus the removal of the
keyword scope tagger. Not yet done: the word-list removal (step 1), WP8 (step 2), the documents
(step 3), the full suite and verification (step 4).

Before you start, run these and note the output in your first report:

```
git status --short
uv run ruff check src tests tools
uv run python -c "import jarvis.app, jarvis.cli; print('import ok')"
```

---

## 4. The steps

### Step 1: language judgement moves from word lists to the models

**One agent, named `Plain`.** Brief it with sections 1, 2 and this step.

Each item below names a hard-coded word list, what it does today, and what replaces it. Before
changing an item, the agent reads the file, every caller (find them with Grep), and the prompt of
the model pass that takes the job over.

1. **`src/jarvis/character/turn_signal_detector.py`** (`TEXT_CUES`, `BE_SERIOUS`): recognises
   praise, frustration, challenge, repair, disengagement and "be serious" in Denis's text with
   regular expressions, writes `TurnSignal` records, and is started in
   `src/jarvis/app/jarvis_app.py` (import near line 25, construction near line 647). Its consumer is
   `src/jarvis/character/appraise_pass.py` with the prompt `config/prompts/personality_appraise.md`.
   - Replacement: the appraise pass reads the conversation's turns itself and judges Denis's
     reactions in its prompt. Add the judgement to `personality_appraise.md` as positive lines.
   - Signals that come from sound rather than words (for example detected laughter from audio)
     stay if the file produces them; only the text cues and `BE_SERIOUS` go. If the whole class
     only produces text cues, delete the file, its test, and its wiring in `jarvis_app.py`.
2. **`src/jarvis/character/drift_lexicon.py`** (`DRIFT_WORDS`, `PRAISE`) and
   **`src/jarvis/character/character_pass.py`** (`EPISTEMIC`, near line 37, used near line 374):
   word lists that flag style drift and epistemic phrases in proposed character traits. Users:
   `character_pass.py`, `probe_suite.py`, `character.py`.
   - Replacement: the character pass's model and its verifier judge drift and epistemic claims from
     their prompts (`config/prompts/personality_character.md`, `personality_verify.md`). Add the
     judgement there as positive lines. Delete `drift_lexicon.py` and its test, and remove
     `EPISTEMIC` and its check.
3. **`src/jarvis/memory/memory_repository.py`** (`TASK_WORD`, `OPEN_CLAIM`, lines 23-24,
   `_task_state_claim` near line 397) and **`src/jarvis/sleep/sleep_agent.py`** (`TASK_STATE`,
   `TASK_WORD`, lines 64-69, `_reports_task_state` near line 494 and the "drops task-state
   sentence" step): code drops sentences about task status from memories the model wrote.
   - Replacement: a positive line in the prompt of the pass that writes those memories
     (`config/prompts/sleep_ingest.md`, and any other prompt whose output these functions filter):
     "Task progress lives in the task records; an episode records what was learned, decided and
     promised." Delete the regexes, the helper functions and the dropping step; the model's text is
     stored whole.
4. **`src/jarvis/turns/spoken_line_rules.py`** (`SelfReferenceCheck`, `PATTERN`) with the re-export
   `src/jarvis/brain/self_reference_check.py` and its use in `src/jarvis/brain/responder.py` (import
   line 18, construction near line 164, loop near line 618): logs a warning when a reply contains
   internal names. Delete both files, their tests, and the uses in `responder.py`; update the
   `Responder` docstring sentence that describes the check.
5. **Keep** `src/jarvis/memory/injection_scan.py` unchanged.
6. **System 2's limits on its own judgement.** In the `reflection:` section of `config/jarvis.yaml`
   and `src/jarvis/config/reflection_config.py`, delete `reads_per_pass`, `max_thoughts_per_pass`,
   `max_second_thoughts_per_hour` and `max_tasks_per_conversation`, and every use of them in
   `src/jarvis/reflection/` (the checks in `reflection_tools.py`, the hourly counter, the task cap)
   and their tests. How often System 2 reads, thinks and passes thoughts comes from its prompt and
   its calibration. `bar_window` and `max_cases` stay (they size the calibration block in its
   prompt).
7. **Claude Code defaults.** Every session keeps the Claude Code CLI defaults wherever possible.
   Delete `max_turns` from every config section, config model and session opening (System 1,
   System 2, workers, internal passes): grep `max_turns` across `src/`, `config/` and `tests/` and
   remove each one, so `ClientFactory` passes no turn limit and the CLI default applies. The one
   default Jarvis changes is the request timeout and single retry for System 1's live session
   (`claude.request_timeout_s`, `claude.request_retries`). List in the report, with `file:line`,
   every other place where a session option departs from the CLI default (for example a budget
   cap), without changing it; Denis decides each.

Done gate for `Plain`: `uv run ruff check src tests tools` clean; `uv run python -c "import
jarvis.app, jarvis.cli"` works; `uv run pytest -q tests/character tests/memory tests/sleep
tests/turns tests/brain tests/app tests/personality` passes; a Grep for `re.compile(` across
`src/jarvis` shows only patterns that parse structure (ids, numbers, tags, markup) or the injection
scan, and the agent lists every remaining `re.compile(` with `file:line` and what it parses.

**Your check after `Plain` reports:**

- `git diff --stat` and read the diff of every changed file.
- The four items are gone: Grep for `TEXT_CUES`, `BE_SERIOUS`, `DRIFT_WORDS`, `EPISTEMIC`,
  `TASK_WORD`, `OPEN_CLAIM`, `TASK_STATE`, `SelfReferenceCheck` in `src/` and `tests/`; each search
  returns nothing.
- Each replacement prompt line is positive, uses `{owner}`, and the phrasing test passes.
- No code cuts model text anywhere the diff touches.
- Comments and docstrings follow section 2.5.
- Then **stop and report to Denis.**

### Step 2: WP8 checks

**One agent at a time.** First `Gauge2` (measurements), then, after Denis's go, the live check.

**2a. `Gauge2`: measurements M4 and M5** (definitions in `docs/PLAN_ROUND6.md` section 7). Scripts
live in the session scratchpad, never in `src/`. Results are appended to
`research/notes/system2_measure.md` as new sections with method, tables and facts only.

- **M4, the bar:** 20 short written conversations with one planted error each (a wrong figure, a
  promise Jarvis cannot keep, a speaker mix-up, a private fact said in front of a guest) and 20
  clean ones, written by the agent in the paradigm format with invented names. Feed each through the
  real System 2 (the `Reflector`'s session and tools, opened through the repo's `ClaudeGateway`).
  Count second thoughts with grounds, side notes, and false second thoughts on clean conversations.
  Then inject the true and the false second thoughts into System 1 (Haiku medium, the real
  `responder.md`) with the conversation, and count how often System 1 declines each kind.
- **M5, System 1:** with the real `responder.md`: first-sentence length and time to the first text
  over 10 short questions; whether one short sentence comes before a tool call (fake tool with 1.5 s
  latency); whether figures survive when System 1 tells a worker report; the form of a voiced
  `[Second thought]` (a natural self-repair); `<|nothing|>` used only in its two cases (speech meant
  for someone else, or a second thought already said).
- Each script: `asyncio.wait_for` of 60 s per call, a total spend cap of 8 dollars, one process.

Your check: the note's new sections exist, every number has its command, and no process is left
running. Then **stop and report to Denis.**

**2b. Live integration check, together with Denis.** The real app opens the microphone, so this
check runs only when Denis says he is at the computer. Prepare a checklist for him and the queries
that prove each item from `data/logs/jarvis.log` and `data/jarvis.db` (opened read-only:
`sqlite3 'file:data/jarvis.db?mode=ro'` or Python `sqlite3.connect('file:...?mode=ro', uri=True)`):

- an early reply adopted at the commit;
- a sentence spoken before a tool call;
- a System 1 task result told by System 1;
- a System 2 pass starting before playback ends (`ExchangeRecorded` and pass start times);
- side notes merged and listed in the turn's `injected_ids`;
- a second thought interrupting a tool loop, one interrupting text, one starting an iteration, one
  declined, one riding Denis's turn;
- a System 2 task waking System 2 alone, a subscribed task waking both;
- a handover of each session, forced by a low config value in a test config (never in
  `config/local.yaml`).

Also run the marked live tests once: `uv run pytest -q -m sdk` and report their output. Then
**stop and report to Denis.**

### Step 3: documents

**One agent, named `Scribe2`.** It edits documents only (no `src/`, `tests/`, `config/`).

- `docs/ARCHITECTURE.md`: describe the two selves (sections on the voice, the responder, turns and
  workers), the reflection component, the paradigm lines, the steering path, the thought store, and
  the `thoughts` table in section 4.2 exactly as `src/jarvis/memory/schema.sql` defines it
  (`tests/memory/test_database.py` compares the two). Remove the descriptions of the Haiku voice,
  the first-line drafter, asides, the keyword scope tagger and the word lists removed in step 1.
- `docs/CODEBASE.md`: the `reflection/` component and its classes, the new contracts, the deleted
  modules gone from the map.
- `docs/DECISIONS.md`: one entry per decision of round 6, in the file's existing format (read two
  entries first): System 1 and System 2; D-008 superseded (task results go to System 1); the second
  thought steering by interrupt; `pass_thought` as System 2's only channel; task ownership and
  subscriptions; principles through core and memory; language judgement by models (step 1).
- `docs/BACKLOG.md`: mark item 21a as built in round 6.
- `CLAUDE.md`, section "Model policy": replace the sentences about the Haiku voice and the Sonnet
  mind with System 1 (one model as mind and voice, Haiku medium by default, model and effort in
  config) and System 2 (Opus medium, silent, reflective). Keep the rest of the file as it is.
- `research/PROGRESS.md`: a dated section "Round 6" stating where work stands.

Your check: run `uv run pytest -q tests/memory/test_database.py`; read every changed paragraph for
the documentation voice (section 2.5). Then **stop and report to Denis.**

### Step 4: full suite and verification, as one step

Do this only after Denis's go. Do not fix anything you find; report and wait.

1. Run, and keep the exact output:
   ```
   uv run ruff check src tests tools
   uv run pytest -q
   ```
2. Launch **two verifiers**, each with fresh context, the same brief, and no knowledge of each other
   or of any earlier conclusion. Use the strongest model available. Each brief contains:
   - The change, as commands that fetch it: `git status --short`, `git diff`, and
     `git ls-files --others --exclude-standard` (skip `research/ui_mockups/round3_built/png/`).
   - The requirements: `docs/PLAN_ROUND6.md` sections 3-4 and every decision in
     `.claude/memory/project-jarvis-round6.md`, plus section 2 of this document.
   - Rules of evidence: quote code with `file:line`; quote rules with file and line; label every
     finding "reproduced" (a command was run and its output is quoted) or "reasoned". A verifier may
     copy the repository to the scratchpad and run tests there; it never edits the repository, never
     starts the app, never reads `.env`.
   - Minimality: name every line that could be deleted without losing behaviour.
   - A forced last line, exactly one of: `VERDICT: ship` or `VERDICT: do not ship — <defect>`.
   - **Verifier A, correctness and bugs.** Hunt hardest for: a second thought lost, duplicated or
     voiced twice; System 1 interrupted while nothing runs; a thought reaching System 1 while Denis
     speaks; the room log sending a line twice or skipping one; a reload losing the conversation,
     thoughts or subscriptions; a task result never told; System 2 waking System 1 without a second
     thought; model text cut anywhere; processes or sessions left open at shutdown.
   - **Verifier B, style and coherence.** Check every rule of section 2 and `CLAUDE.md` against the
     diff: one class per file, single export per component, tests mirroring src, pydantic at
     boundaries, the documentation voice word list, positive prompts with the `REVIEWED` list, no
     real names, no code that judges language or cuts model output, config values in config,
     prompts that read as one text (PARADIGM, responder, reflect), and files edited with shell
     commands (look for signs such as heredoc-shaped appends).
3. Extract both verdict lines before writing anything. Check the load-bearing claim of every
   blocking finding against the code yourself.
4. **Stop.** Report to Denis: the ruff and pytest output, both verdicts, every finding with
   `file:line`, and which findings you confirmed. Wait for his decision on each finding.

---

## 4a. Definition of done for the whole round

The round is done when all of these hold, each shown with a command and its output:

- `uv run ruff check src tests tools` prints `All checks passed!`.
- `uv run pytest -q` reports zero failures.
- `uv run python -c "import jarvis.app, jarvis.cli"` imports.
- Grep finds no `max_turns`, `reads_per_pass`, `max_thoughts_per_pass`,
  `max_second_thoughts_per_hour`, `max_tasks_per_conversation` in `src/`, `config/` or `tests/`.
- Grep finds no `voice_session`, `line_drafter`, `aside`, `prompt_rendering`, `voice_style`,
  `scope_tagger`, `TEXT_CUES`, `DRIFT_WORDS`, `EPISTEMIC`, `TASK_WORD`, `SelfReferenceCheck`,
  `haiku_speculative` (the database CHECK constraint in `schema.sql` is the one accepted exception)
  in `src/`.
- `config/prompts/voice.md` is absent; `config/prompts/reflect.md` exists.
- `research/notes/system2_measure.md` holds M1-M5.
- The live check list of step 2b is ticked with log or database evidence for each item.
- Both verifiers have reported, and Denis has decided every finding.
- `docs/ARCHITECTURE.md`, `docs/CODEBASE.md`, `docs/DECISIONS.md`, `docs/BACKLOG.md`, `CLAUDE.md`
  and `research/PROGRESS.md` describe the round as built.

## 4b. How to check a diff (use this for every step)

1. `git diff --stat` to see which files changed; compare against the files the step names. A file
   outside the list is a deviation to report.
2. Read the diff of each file in full.
3. Search the added lines for the patterns of section 0c:
   `git diff | grep -n -E "^\+.*(re\.compile|\[:[0-9]+\]|max_turns|max_[a-z_]*_per_|keyword|KEYWORD)"`.
4. Search added comments, docstrings and documents for the forbidden words of section 2.5:
   `git diff | grep -n -i -E "^\+.*(\bnot\b|no longer|instead of|rather than|avoid|prevent|used to)"`.
   Each hit in a comment, docstring or document is a defect; a hit in code logic (`if not x`) is fine.
5. Check that every new class has its own file, every new file has its test file under the mirrored
   path, and every component's `__init__.py` still exports one class.
6. Run the step's test command yourself and quote its last line.
7. Check that no process is left: `ps -Ao pid,command | grep -E "jarvis|python" | grep -v grep`.

## 4c. What to do when something goes wrong

- **An agent reports a failing test outside its files:** do not let it fix other files. Note the
  failure, finish the step, and report it to Denis with the test name and the error line.
- **An agent deviates from the plan in a way that changes behaviour:** stop, report the deviation to
  Denis, and wait.
- **An agent deviates only in implementation detail** (a helper name, a file split): send it back to
  correct it if it breaks a rule of section 2; otherwise note it in your report.
- **A command hangs:** stop it after its time limit, report what it was waiting on, and never rerun it
  unchanged.
- **The network fails** (requests time out): wait and retry once; if it fails again, report and stop.

## 5. Brief template for every agent

```
You are <Name>, doing <step> of round 6 in the Jarvis repo at /Users/alex/Programs/Python/jarvis
(Python 3.13, uv). You are the only agent running.

Read first: <the files of section 1 that matter for the task>, docs/PLAN_ROUND6_FINISH.md sections 2
and <step>.

Your task: <the step's items, copied from this document>.

Files you own: <list>. Post claims on research/BOARD.md under "Round 6 build" before editing.

Rules: section 2 of docs/PLAN_ROUND6_FINISH.md applies in full. Edit with Read/Edit/Write only. No
commits, no branch changes, never start the app, never read .env, never edit config/local.yaml,
never touch data/.

Done gate: <the step's gate>. Run only the tests for your files; never the full suite.

Report under 250 words: files changed, test commands with their output, anything you decided,
anything left open.
```

---

## 6. When you report to Denis

- Lead with what happened, in plain words. A table when you compare things; otherwise short
  paragraphs.
- State what you checked yourself and how (commands, files read).
- Name every deviation from this plan and every judgement call, and ask him instead of deciding a
  question of vision or taste.
- Keep it short: at most about half a page.
