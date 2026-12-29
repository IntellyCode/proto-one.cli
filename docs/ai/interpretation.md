# interpretation: essays on how the two of them work together

**Owns.** `Interpretation` (`interpretation.py`), the package's one export: System 1's three tools,
its prompt section, the nightly task. Behind it `NightClock`, `InterpretationRun` (one background
job) with `Finder`, `Interpreter`, `SubjectQueue`, `ReadingSessions` (how every session opens),
`ReadingTools`, `EssayTools`, and `RunReport`. The essays' files belong to [notes](notes.md), the
record's pages to [memory](memory.md), the prompts are `config/prompts/noticing.md`,
`interpretation.md` and `responder_interpretation.md`. Experimental
(`experimental.interpretation`, off as shipped).

**Contract.** `Interpretation(config, gateway, memory, notes, prompts, owner, time_sense, learn,
publish, open_file, now, sleep)` with `tools`, `prompt_section()` and `run()`. `MindBuilder` builds
it only when enabled; `AppLifecycle` runs `run()` among the background tasks.

- `start_interpretation_run()` answers at once: begun, already under way since a time, or the
  gateway's refusal while usage is spent. One run at a time.
- `show_essay(name)` opens the essay's file with `open`; `close_essay(name, reason)` closes it.
- `prompt_section()`: `responder_interpretation.md` and the essay index, written anew for each
  session.
- `run()` starts a run at `at` each night. Cancelling it cancels the run under way, whoever started
  it; shutdown and reload cancel the background tasks before the agents and the brain close.
- The end of a run is one `Notice` (`status`, key `I-...`, no expiry) of `[Status]` lines: who
  started it and when it ended, what went wrong, and each essay written with title, name, time,
  whether it waits for him and its summary. A run he asked for always reports, one he asks about
  while it runs included; a night's run reports essays alone.

**NightClock.** The next `at` strictly after now in `time.timezone`, compared with the wall clock
every 30 s; a night noticed more than 5 minutes late is let go.

**The run.** `await InterpretationRun(...).run(asked) -> RunOutcome(subjects, written, failed,
skipped, search_failed, usage_stopped)`. It knows no clock times, notices or System 1.

1. The memory pass runs first (`Reflector.start`). Cancelling the run leaves it running.
2. A run he did not ask for stops here when he has said nothing on record since the last finished
   run (`kv` `interpretation.last_run_ts`, the start of that run). A run is finished when the
   finder ends normally and usage lasts.
3. The finder (effort high, job `interpretation-find`) hands each subject on with
   `interpret_subject(name, subject, where_to_look)`, which answers at once. A name is taken once.
4. Each subject gets its own session (effort medium, job `interpretation-<name>`), `max_running` at
   once, its message holding the thread index beside the earlier essay, with `save_essay` and `edit_essay` bound to the essay of that name. An essay saved counts
   as written; a subject without one is in `failed`. Spent usage starts no further session.

**Finder message.** Its sections: the threads, the essays, the last run, when the conversations
begin, and `His words`: how many turns he said since the last run (in all on the first run), the
pages they fill in `read_conversation` with `only_his_words`, and from when to when; a plain
sentence when he said nothing. The count is `ConversationReader.owner_extent`, computed in SQL.

**Sessions.** Role `interpretation`, one question each, `budget_usd` per session, one hour at most
(assumed). Tools: `read_conversation`, `search_conversations`, `recall_thread`, `Read`, `Glob`,
`Grep`, plus the caller's. File tools read `src`, `docs`, `config` and `<data_dir>/logs`, write
nothing, and have `debug*.log` closed, since it holds off-the-record speech. Settings files:
`<data_dir>/run/interpretation/<job>.settings.json`. The message starts with the date and
`MEMORY.md`.

**Invariants.** No session writes a file or the database; an essay changes only through its draft.
Off-the-record words reach no session. An essay the owner wrote into is kept.

**Open.** Essay quality, cost and duration are unmeasured. Whether System 1 keeps quiet about news
at night rests on its prompt and is unmeasured: a turn the news starts carries no `[Context]` time
block, so the first `[Status]` line names when the run ended.

**Tests.** `tests/interpretation/`: `test_interpretation.py` through `Interpretation` with a set
clock, `test_interpretation_run.py` through `run()`; both with the fake gateway (`UseTool` calls a
session's real tool) and real notes and memory. `tests/scenarios/test_interpretation.py`: the whole
app, off leaving no trace included.
