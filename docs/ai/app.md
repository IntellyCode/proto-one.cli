# app: building and running Jarvis

**Owns.** `JarvisApp.run` builds one `AppParts` through four builders in order (`CoreBuilder`:
bus, memory, owner name, time sense, prompts, startup and shutdown, gateway, lexicon;
`ToolsBuilder`: send gate, Mac part over `parts.access`, skills; `MindBuilder`: the one `Notes`,
intentions, reload and shutdown triggers, sessions, listening, notices, the `Interpretation` when
enabled (`parts.interpretation`, else None), the brain with every System 1 tool;
`VoiceBuilder`: speech in and out, UI, the turn controller) and `AppLifecycle` (start, wait, reload,
close). `Startup` (load steps, readiness per system; input opens once mind and voice are ready),
`Shutdown` (close steps in reverse), `Preflight` (startup guard), `ModelFetcher` (pinned
revisions, SHA-256), `Initializer` (`jarvis init`, safe to rerun), the Ctrl+R reload (`ReloadState`,
`ReloadPreflight` runs `uv sync`, then imports and loads the settings a new process would load), `LoopWatch`, `LogSetup` (`jarvis.log`
INFO health, `debug.log` DEBUG record, rotation and retention), `HealthBeat`.

`TranscriptionApp` (`jarvis --transcription`): lexicon, the machine's recogniser, keys, typer
and badge, `DictationMic`, `Transcription`, the cues through `sounddevice.play`. No Claude, no
database, no terminal UI, no voice, no embedder. Its imports take 140 MB resident on this Mac
against 217 MB with the full app's (both before weights); Parakeet's memory in this mode is
unmeasured. `InstanceLock`: one Jarvis program per data folder, an `flock` on
`data/run/instance.lock`; a reload passes the descriptor to its successor through `os.execve`.

**Start guard.** `Preflight` stops a start with one line per problem, among them an
`ANTHROPIC_API_KEY` in the environment (Claude runs on the subscription login), a logged-out
Claude, a link under `data/` or `models/` that leads outside both, and missing weights.
`ReloadState` is honoured when it is at most an hour old.

**Machine.** `cli` builds `this_machine(config)` and hands it to `JarvisApp`, `Preflight`,
`ModelFetcher` and `Initializer`; see [machine](machine.md).

**Platform.** `jarvis.cli` imports with Apple libraries, MLX, `termios` and `resource` absent, and without
Claude or database modules: the packages `app`, `ui`, `memory`, `mac`, `speech` and
`personality` load their class on first use; `ReloadPreflight` imports the app explicitly;
`tests/app/test_platform_imports.py` holds that boundary. Each Apple, MLX, `termios` and
`resource` import sits at its use. The memory figure in `StatusPublisher` and `HealthBeat` is left
out where `resource` is missing. `Preflight.check` requires the weights of the engines in use in voice mode only,
and `Preflight.warnings` lists settings Jarvis starts without.

**Adding a component** touches each place once: the package and its tests, a contract in
`contracts/`, a config section with defaults in `config/jarvis.yaml`, a `Role` for a Claude call,
a store tested on what it reads back, wiring in one builder with `Startup.register` and
`Shutdown.register`, UI through bus events only.

**Decisions.** D-091 loop watch; D-104 pinned downloads; D-201 builders and lifecycle; D-520,
D-549 `jarvis init`; D-521 a resumed session skips the warm-up; D-535 one `jarvis` command;
D-547 logging; D-591 one Jarvis per data folder, transcription by itself.

**Preference.** Show each system coming online; accept input only once voice and mind are up.

**Leak.** Four concerns in one package: composition, installation (`init`, model fetch, command
installer, Claude login), reload, logging.

**Tests.** `tests/app/`. Two app tests that enumerate threads by name are flaky in a
full run and pass alone.
