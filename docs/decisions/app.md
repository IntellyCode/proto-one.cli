# Decisions: Start, reload, settings, machine, helpers, logging, tests

- Builders compose the app; what differs by computer is one `Machine` record (D-201, D-582).
- Settings are what one may want to set; an unknown key stops the start (D-584).
- `jarvis.log` is health, `debug.log` the record; message bodies reach no log (D-547).

## D-091 Every loop ends, and the loop watch reports a stall
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-584.
**Decision:** data-driven loops advance at least one step per pass. `LoopWatch` writes every
thread's stack to `data/logs/stalls.log`, once per stall, when the event loop stands still for 5 s
(a constant, D-584).
**Why:** a loop that stalls on the event loop stops the timers, the terminal and every turn; the
dump names the code holding it.
**Dropped:** a timeout on each loop, and a dump at every watch wake (one stall fills the file).

## D-103 The log records events; words live at DEBUG
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-547.
**Decision:** the log records events; heard and written text stays at DEBUG. Log files 0600,
directories 0700, `diagnose=False`. The two files and their levels are D-547.
**Why:** a DEBUG default logged 14,398 traceback lines with transcript text in 32,890 lines, and
loguru's default puts local variable values into each traceback.
**Dropped:** a process-wide `umask`, which changes the files of every library.

## D-104 Downloads and dependencies are pinned
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-582.
**Decision:** model downloads pass pinned revisions or SHA-256, and a mismatch deletes the part
file and raises; runtime dependencies carry `==` versions from `uv.lock` (`livekit` and
`unicodeit` carry `>=` in `pyproject.toml` today).
**Why:** the weights and packages in use are the ones measured and tested on this machine.
**Dropped:** latest revisions and version ranges.

## D-185 Tests check deterministic code
**Status:** accepted, 2026-11-13, orchestrator.
**Decision:** prompt and document wording stays out of the suite, apart from the guards: the
negation list, the banned internal terms, the `{owner}` placeholders, every prompt loads.
**Why:** wording changes with the owner's direction, and a test that pins a sentence fails on every
reword.

## D-201 Builders and a lifecycle compose the application
**Status:** accepted, 2026-11-13, orchestrator.
**Decision:** `JarvisApp.run` builds one `AppParts` through `CoreBuilder`, `ToolsBuilder`,
`MindBuilder`, `VoiceBuilder`; `AppLifecycle` owns start, wait, reload and close.
**Why:** adding a component touches the one builder of its concern, and start and shutdown keep the
registration order.

## D-204 Control events stay; telemetry drops its oldest
**Status:** accepted, 2026-11-13, Denis.
**Decision:** at a subscription's bound (256) a lossy event (`VadFrame`, `PartialTranscript`) drops
its oldest; control events are held past the bound.
**Why:** a typed line, a result or a speech start reaches its subscriber however busy the loop is,
in publish order.
**Answers:** VAD frames at 31/s pushed a typed line out of a full queue.

## D-231, D-233 The suite runs on two workers, each test time-limited
**Status:** accepted, 2026-11-13, orchestrator; `-n 2` on Denis's word.
**Decision:** the suite runs on two workers (`-n 2`), each test time-limited by `pytest-timeout`:
30 s (`pyproject.toml`), 600 s for `models`, `sdk`, `perf` (`tests/conftest.py`).
**Why:** `-n 2` ran 3,257 tests in 33.7 s against 54.3 s serial, one heavy process. A hang fails by
name and the run continues.
**Dropped:** a limit per test, and 60 s as the default.

## D-298 `config/local.yaml` loads by itself
**Status:** accepted, 2026-11-14, orchestrator.
**Amended by:** D-584.
**Decision:** the owner's `config/local.yaml` merges key by key over `config/jarvis.yaml`;
`--config` names another file. An unknown key stops the start (D-584).
**Why:** the owner's settings apply on every run.
**Dropped:** `--config config/local.yaml` on every run.

## D-470 Global keys for interrupt and mute
**Status:** accepted, 2026-11-22, Denis.
**Amended by:** D-582.
**Decision:** Option+Command+` interrupts, Control+Command+M mutes, from any app, through Carbon hot
keys in a helper process (no Accessibility permission, every layout). `ui.global_keys` sets them;
the keys are a machine driver (D-582).
**Why:** registration by key code fires under every keyboard layout
(`research/notes/r11_hotkeys.md`). The defaults leave Control+Option, VoiceOver's pair, free.

## D-473 One toolkit for helper processes
**Status:** accepted, 2026-11-23, Denis.
**Amends:** D-463.
**Amended by:** D-582.
**Decision:** `jarvis.helpers`: spec on stdin, ready within 10 s, restart on unplanned exit, stop
after three exits in 60 s. Audio, hot keys and badge run on it; a helper module imports only what
its work needs. Its wake comes over stdout (D-582).
**Why:** the hot-key host fell from 86.2 MB and 561 modules to 23.1 MB and 79 modules
(`research/notes/r11_helpers.md`).
**Dropped:** `multiprocessing` spawn, whose child re-runs the parent's main module (274 MB).

## D-520 A bundled plugin and one `jarvis init` for new installs and upgrades
**Status:** accepted, 2026-11-27. Extends `skills.owner_plugin_dir`.
**Amended by:** D-522, D-549, D-582.

**Decision:**
- `plugin/` in the repository root is a local Claude Code plugin named `jarvis`
  (`.claude-plugin/plugin.json`) with copies of `landau-thinking` and `skill-template`. Every
  session that gets plugins (System 1, agents) loads it, then the owner's optional
  `skills.owner_plugin_dir`. The "Your skills" listing names each skill `<plugin>:<skill>`, the
  plugin name being the manifest's `name` or the folder name.
- The memory pass reads `landau-thinking` and `skill-template` from the bundled plugin and writes
  learned skills to `memory_file.skills_dir` (default `~/.claude/skills`), created when missing.
- `jarvis init` is the first-install and upgrade path and a second run changes nothing: folders
  (`data/`, `backups/`, `memory/`, the skills folder), a once-only backup of the earlier database
  (sqlite backup API) and memory files to `data/backups/pre-lean-<stamp>/`, the stored owner's name
  kept, `core.md`, `MEMORY.md` seeded from the old database while it is absent, **(the backup and
  the seed left with D-549)** then checks of the
  models, the bundled plugin and the macOS permissions readable without a prompt (Accessibility,
  Screen Recording, Input Monitoring, Calendars, Reminders).
- A normal start whose folders, backup or seed step is pending prints one line naming
  `jarvis init`, then starts.
- `fetch-models` without names downloads `ModelFetcher.required()` (the defaults, plus `qwen` while
  `tts.engine` is `qwen`); `--list` prints each model's state, folder and repository and downloads
  nothing. The Pocket TTS weights fill the Hugging Face hub cache; the other models fill `models/`.

**Why:** a clone of `main` has to work for a new user and for an owner of an earlier Jarvis data
folder
without the owner's own skills folder; the bundled copies carry the memory pass's two skills, and
the backup keeps the earlier data recoverable.

## D-522 One skills folder, the owner's plugin; init asks before touching CLAUDE.md
**Status:** accepted, 2026-11-27. Amends D-499 and D-520.
**Amends:** D-461, D-483, D-499, D-520.

**Decision:**
- `memory_file.skills_dir` is removed. The memory pass writes learned skills, its `skills.json`
  ownership manifest and its git history into `<skills.owner_plugin_dir>/skills/`, the folder every
  session loads. `skills.owner_plugin_dir` defaults to `<paths.data_dir>/plugin`, so `--data-dir`
  moves it; an owner who points it at his own plugin root (a folder holding `skills/`) shares his
  skills with Jarvis. The committed `plugin/` stays Jarvis's built-in skills and the pass never
  writes there.
- `jarvis init` creates `data/plugin/skills/` and `.claude-plugin/plugin.json` named `owner` for the
  default location; a plugin root the owner set keeps its own files.
- Skills history turns on where the skills folder lies inside a git repository the owner already
  has (root at the skills folder, the plugin folder or above, and not ignored by it); every git
  command is limited to the paths under the skills folder. Jarvis creates no repository; without
  one, skills are written plainly and the log says history is off.
- `jarvis init` asks `May I add a short section to <path> so your Claude Code sessions know Jarvis
  can message them? [y/N]`. Yes adds the section once; no or an empty answer skips it. Without a
  terminal the step skips and prints `--claude-md-section`, the flag that adds the section without
  asking. A file that holds the section is reported without a question.

**Why:** one folder serves the owner's skills, the pass's writes and the sessions' loading, and
init changes a file outside the repository only with the owner's yes.

## D-535 One `jarvis` command starts the clone from any folder
**Status:** accepted, 2026-11-29.

**Decision:** how the owner starts Jarvis without changing into the repository.

**Chosen option:** `jarvis install-command [--path FILE]` writes `~/.local/bin/jarvis` (the
default path), a shell script marked as the launcher that runs
`exec uv run --project <repository> jarvis "$@"`. Every start uses the clone's `.venv`,
configuration and `data/`, which Jarvis finds from its own file location, and relative arguments
such as `--config ./x.yaml` keep meaning the folder the owner typed in. A later run replaces an
earlier launcher; a file without the launcher's marker stays untouched and the command exits 1.

**Reason:** Denis's decision of 2026-11-29: `jarvis` works from any folder. A launcher script keeps
every package inside the project's `.venv`, the one place packages are installed.

## D-547 Logging: a health log and a debug record
**Status:** accepted, 2026-12-02.
**Amends:** D-103.
**Amended by:** D-584.

**Chosen option:** Jarvis writes two files in `data/logs/`, each created with mode `0o600` in a
folder with mode `0o700`. `jarvis.log` is the health log at INFO. `debug.log` is the debug record at
DEBUG and exists when `logging.debug` is on; `config/jarvis.yaml` ships it `false`, and the owner's
`config/local.yaml` sets it `true`. `LogSetup` adds both sinks with `enqueue=True` and
`diagnose=False`, and it replaces the level setting of D-103.

INFO is health: a line is INFO when it answers whether Jarvis runs correctly, and it fires a few
times per run or per heartbeat. The INFO calls under `src/` are fixed by `tests/test_log_levels.py`.
WARNING and ERROR mark faults the owner may notice. A recurring routine condition logs at DEBUG. The
`Health:` line carries the uptime, turn and reply counts, agents, resident memory, loop lag, the
audio mode, the mind, the voice and the usage state, every `logging.heartbeat_min` (15) minutes.
**(a constant, D-584)**

The debug record carries identifiers, counts, names, states, the thresholds with the values compared
against them, timings, and each tool's name, outcome and duration. The bus writes each event as
`Event: type=<class>` followed by its scalar fields and its string fields named `*_id`, `id`,
`name`, `state`, `kind`, `mode`, `reason`, `role`, `label`, `phase` or `outcome`. Message bodies
reach no log file: model text, tool arguments and results, memory text and conversation text are
kept in the turn log, `TurnLog`. The text a log line holds is the transcript that speech recognition
returns, in the audio and speech-to-text lines. Each string value is written repr-quoted.

Each file rotates at `logging.file_mb` (50 MB) or when the local date changes. A rotated file takes
the name `<sink>.<creation time>.log`. The raw logs `native.log` and `stalls.log` over `file_mb` get
a date stamp at start. `LogRetention` runs at start and at each rotation over `data/logs/`: it
deletes each file whose last write is older than `logging.keep_days` (14), then the oldest files
while the folder exceeds `logging.max_total_mb` (2048). The live files `jarvis.log`, `debug.log` and
`native.log` stay under the sweep. Helper stderr lines of the audio and hotkey helpers are DEBUG
lines in `debug.log`, tagged `helper=` and `pid=`; `audio.log` and `hotkeys.log` age out through
retention.

The estimated volume with debug on is 50,000 to 80,000 lines, 10 to 20 MB per day, and 150 to 300 MB
per fortnight, within the budget. The estimate is unmeasured; the first live run measures the bytes
per turn.

**Why:** The health log stays short enough to read in a minute. The debug record joins to the turn
log and to the sessions and agents by the `run=`, `conv=`, `turn=`, `utt=`, `gen=`, `session=` and
`agent=` ids and by time.

## D-549 `jarvis init` holds the folders, the section and the checks
**Status:** accepted, 2026-12-02.
**Amends:** D-471, D-520.
**Amended by:** D-587.

**Decision:** `jarvis init` creates the data folders, offers the CLAUDE.md section, and reports the
models, the bundled plugin and the macOS permissions. `DataFolder` holds the folder list, the
manifest and `pending`. The `memory-seed` command is gone; the Brain's first start writes a missing
`MEMORY.md` through `MemorySeed`. **(an empty file with its headings, since 2026-12-28; `Notes` owns
it, D-587)**

**Why:** the one-time backup into `data/backups/pre-lean-<stamp>/` and the memory seed from the old
database belonged to the move from the full Jarvis; that move is complete.

## D-582 What differs by computer is one record
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-470 and D-559.
**Amends:** D-104, D-470, D-473, D-520, D-542, D-559.

**Decision:** `machine.Machine` holds the recogniser, embedder, clipboard, typer, keys, badge and
permissions, each empty by default. `this_machine(config)` is the one reader of `sys.platform`,
and composition roots alone import `machine`. Voice mode needs a recogniser; every other empty
field leaves its feature out. An engine names its own weights. A process builds one typer. The
badge runs on `Helper`, the helper protocol uses stdin and stdout alone, and `SessionWatcher`
looks at watched files on a timer. Sound and voice engines stay as built.

**Why:** Another system starts Jarvis in text mode and gains one driver per file written, while
the Mac behaves as before.

**Assumptions:** Audio pump wake-up over stdout equals the wake pipe (measured on a synthetic
stream, 1480 wakes, p99 0.04 ms in both). The global keys, the badge on screen and typing through
the shared typer are tried with fakes only.

## D-584 Settings are what one may want to set
**Status:** accepted, 2026-12-29; Denis's live test is pending.
**Amends:** D-091, D-092, D-093, D-298, D-483, D-524, D-542, D-544, D-547, D-554, D-555, D-560,
D-564, D-566, D-567.

**Decision:** A number no user sets (matcher weights, guards, app timeouts, ticks, thresholds of a
trained head) is a named constant beside its reader; a value the scenario rig changes and no user
sets is replaced through `tests/rig/seams.py`. Every config model refuses an unknown key with one
line naming key, file and nearest key. A removed key (`config/removed_keys.py`) is named once and
ignored, so an older `local.yaml` still starts.

**Why:** A misspelt or moved setting is named at the start, and the settings file shows what one may
want to set.

**Assumptions:** The settings kept in doubt (`turns.backchannel_ms`, `responder.context_window`,
`audio.foreground_margin_db`, `audio.min_speech_dbfs`) are ones a user may tune.
