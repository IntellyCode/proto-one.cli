# interpretation: what Jarvis makes of how the two of them work together

**Owns.** `InterpretationRuns` (`interpretation_runs.py`), the package's one export: System 1's five tools,
its prompt section, the nightly task. Behind it `NightClock`, `InterpretationRun` (one background
job) with `Finder`, `Interpreter`, `SubjectQueue`, `RunState`, `ReadingSessions` (how every
session opens), `ReadingTools`, `InterpretationTools`, and `RunReport`, which words the
end of a run and the answers about one. The interpretations' files belong to [notes](notes.md), the
record's pages to [transcript](transcript.md), the prompts are `config/prompts/noticing.md`,
`interpretation.md` and `responder_interpretation.md`. Experimental
(`experimental.interpretation`, off as shipped).

**Contract.** `InterpretationRuns(config, gateway, memory, notes, prompts, owner, time_sense, learn,
publish, open_file, now, sleep)` with `tools`, `prompt_section()` and `run()`. `MindBuilder` builds
it only when enabled; `AppLifecycle` runs `run()` among the background tasks.

- `start_interpretation_run()` answers at once: begun, already under way since a time, or the
  gateway's refusal while usage is spent. One run at a time.
- `stop_interpretation_run()` cancels the run under way, his or the night's, waits until its
  sessions are closed and answers what was written and what was left. No end notice follows. The
  nightly loop goes on.
- `interpretation_progress()` only reads: who started the run and when, whether subjects are still
  being looked for, and the names written, being thought through and waiting. With none under way,
  when the last one ended since Jarvis started (held in memory).
- `show_interpretation(name)` opens the interpretation's file with `open`; `close_interpretation(name, reason)` closes it.
- `prompt_section()`: `responder_interpretation.md` and the interpretation index, written anew for each
  session.
- `run()` starts a run at `at` each night. Cancelling it cancels the run under way, whoever started
  it; shutdown and reload cancel the background tasks before the agents and the brain close.
- The end of a run is one `Notice` (`status`, key `I-...`, no expiry) of `[Status]` lines: who
  started it and when it ended, how many interpretations were written (new and rewritten apart), what
  went wrong, and each interpretation written, told as new or rewritten,
  with title, name, time, whether it waits for him and its summary. An interpretation closed by then is
  left out. A run he asked for always reports, one he asks about
  while it runs included; a night's run reports interpretations alone.

**NightClock.** The next `at` strictly after now in `time.timezone`, compared with the wall clock
every 30 s; a night noticed more than 5 minutes late is let go.

**The run.** `InterpretationRun(sessions, reader, memory, notes, prompts, time, learn,
max_running, now)`, one object per run: `await run(asked) -> RunState`, `progress() -> RunState`,
and `asked`, which turns true when the owner asks about the run. `RunState` holds the subjects
handed on, where each stands (`waiting`, `working`, `written`, `rewritten`, `dropped`, `failed`),
`finding`, `skipped`, `search_failed` and `usage_stopped`; the queue and the interpreters write it,
and progress, the report and what is kept for the next run are read from it. A cancelled run is
unfinished and keeps its subjects without an interpretation as untold. It knows no clock times of the
night, notices or System 1. Who started the run and when is `Interpretation`'s.

1. The memory pass runs first (`Reflector.start`). Cancelling the run leaves it running.
2. A run he has neither asked for nor about stops here when he has said nothing on record since
   the last finished run (`kv` `interpretation.last_run_ts`, the start of that run). A run is finished when the finder ends normally, usage lasts and some subject
   handed on got its interpretation, or none was handed on. The subjects whose sessions failed are kept
   (`kv` `interpretation.untold`) and the next finder is told them.
3. The finder (effort high, job `interpretation-find`) hands each subject on with
   `interpret_subject(name, subject, where_to_look)`, which answers at once. A name is taken once,
   and a subject with an interpretation is handed on under that interpretation's name.
4. Each subject gets its own session (effort medium, job `interpretation-<name>`), `max_running`
   at once, its message holding the thread index beside the earlier interpretation, with `save_interpretation` and
   `edit_interpretation` bound to the interpretation of that name. An interpretation saved counts as written; a subject whose
   session failed to save one is in `failed`. An interpretation the owner closes while its session runs
   stays closed: the write is refused, and the subject is neither written nor failed. Spent usage
   starts no further session.

**Finder message.** Its sections: the threads, the interpretations, the last run, the subjects still
untold, when the conversations begin, and `His words`: how many turns he said since the last run (in all on the first run), the
pages they fill in `read_conversation` with `only_his_words`, and from when to when; a plain
sentence when he said nothing. The count is `ConversationReader.owner_extent`, computed in SQL.

**Sessions.** Role `interpretation`, one question each, `budget_usd` per session, one hour at most
(assumed). Tools: `read_conversation`, `search_conversations`, `recall_thread`, `Read`, `Glob`,
`Grep`, plus the caller's. File tools read `src`, `docs`, `config` and `<data_dir>/logs`, write
nothing, and have `debug*.log` closed (`DEBUG_LOG_STEM` in `config/logging_config.py`, which also
names the sink), since it holds off-the-record speech. Settings files:
`<data_dir>/run/interpretation/<job>.settings.json`. The message starts with the date and
`MEMORY.md`.

**Invariants.** No session writes a file or the database; an interpretation changes only through its draft.
Off-the-record words reach no session. Each interpretation file a write replaces is
kept in `versions/`.

**Measured** (2026-12-29, on a copy of the data, the SDK's estimate). The finder at high effort
read all weeks in 168 s for about 2.1 USD and handed on eight subjects. One interpreter at medium
effort took 319 s and about 2.6 USD. `budget_usd` 15 per session is a guard several times that.

**Open.** Interpretation quality is unmeasured. Whether System 1 keeps quiet about news at night rests on
its prompt and is unmeasured: a turn the news starts carries no `[Context]` time block, so the
first `[Status]` line names when the run ended.

**Tests.** `tests/interpretation/`: `test_interpretation.py` through `Interpretation` with a set
clock, `test_interpretation_run.py` through `run()`; both with the fake gateway (`UseTool` calls a
session's real tool) and real notes and memory. `tests/scenarios/test_interpretation.py`: the whole
app, off leaving no trace included.

**Counting.** Asked for titles, System 1 sometimes opened with a number he had yet to count: "twelve" for
thirteen (3 of 25 runs, each number wrong). Counted after the list it was right 15 of 15 times. So the
index states how many interpretations stand in it, and `responder.md` says that a spoken number is counted or given.
Both together: 41 of 41 numbers right (Sonnet 5.6, his real session prompt, 2026-12-29).
