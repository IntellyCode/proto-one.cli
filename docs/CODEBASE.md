# Jarvis codebase

This file is the map for a Claude session that continues Jarvis from the repository alone. It
names where things live, how a turn moves through the code, the contracts between components and
the conventions the code follows. `CLAUDE.md` holds the rules of the project and how it is
developed; `docs/ARCHITECTURE.md` holds every contract in detail; `docs/DECISIONS.md` holds the
choices by id (D-001 to D-044); `research/PROGRESS.md` ends with where work stands.

Read in this order: `CLAUDE.md`, `.claude/memory/MEMORY.md` and its files, the last section of
`research/PROGRESS.md`, this file, then the ARCHITECTURE section of the package you touch.

## 1. Package map

Source lives in `src/jarvis/<package>/`, one class per file, and each package's `__init__.py`
exports the one class that composes the rest.

| Package | Exports | Role |
|---|---|---|
| `app/` | `JarvisApp` | builds and wires every component, runs startup and shutdown; `Preflight` (startup guard and the write list), `ModelFetcher`, `AppraisalQueue` |
| `audio/` | `SpeechInput` | microphone, Silero VAD, utterances, Parakeet partials and finals, the lexicon matcher on finals |
| `brain/` | `Brain` | the Opus mind (`Responder`) with its rolling handover, the voice that words every spoken clause, context assembly, the relevance floor, body facts, the `jarvis` tools |
| `voice/` | `Voice` | the long-lived Haiku session that words the asides from the thinking and every answer sentence, with its speaking style and the shared `RollingHandover` |
| `bus/` | `EventBus` | in-process typed events with bounded subscriptions |
| `character/` | `Character` | the evolving character layer: appraisals, duels, accumulation by stable wiki topic, the weekly character pass, probes, seeding, trait export |
| `cli.py` | `main` | the `jarvis` command and its subcommands |
| `config/` | `JarvisConfig` | one pydantic model per section of `config/jarvis.yaml` |
| `contracts/` | records, events, ports, literals | the data and interfaces shared across components |
| `heartbeat/` | `Heartbeat` | Jarvis's own reading between conversations: admission, page choice, the stable wiki topic of a page, the wiki-read tick |
| `ids.py` | `new_id` | prefixed ULIDs (`T-` turn, `M-` memory, `K-` task, ...) |
| `lessons/` | `LessonsConsolidator` | preferences and lessons from the owner's corrections, with promotion |
| `lexicon/` | `Lexicon` | the owner's names and terms: matcher, guard, seed, wiki harvest, the curator that learns from context |
| `memory/` | `MemoryStore` | the SQLite database, every store, the embedder, the retriever, read-back, the migrator |
| `personality/` | `Personality` | the constitution (`core.md`), the character block, the self-model, time sense, the prompt library |
| `sdk/` | `ClaudeGateway` | every Claude session: options, metering, budgets, the wiki confinement and tool budget hooks |
| `sleep/` | `SleepAgent` | the memory passes (ingest with marker resolution and the memory-ops query, gists, daily) and `MaintenanceRunner` |
| `speech/` | `SpeechOutput` | Pocket TTS, the two-lane player, the text-mode stand-in |
| `turns/` | `TurnController` | System 1: turn states, end of turn, the commit sequence, barge-in, backchannels, the proposal gate, pause records, calibration |
| `ui/` | `TerminalUI` | the Textual brain view (the `soc_die` plate and its views, the status line with the mute and connection-trouble states) and the prompt_toolkit line UI |
| `vision/` | `VisionService` | the camera code of a later stage; built only by `JarvisApp(..., vision=True)`, which the CLI never passes (D-017) |
| `wiki/` | `WikiReader` | the one confined reader of wiki pages and their front matter |
| `workers/` | `WorkerPool` | Opus research tasks and single-item escalations |

Configuration and prompts live outside `src/`: `config/jarvis.yaml` (every default),
`config/local.yaml` (the owner's override, gitignored, passed with `--config`),
`config/personality/core.md` (the constitution, edited by the owner), `config/personality/probes.yaml`,
`config/lexicon.yaml` and `config/prompts/*.md` (one prompt per role, `{owner}` substituted by
`PromptLibrary`). `config/prompts/glossary.md` defines the one term per component that every
prompt shares, and the library prepends the definitions each prompt uses. Runtime state is under
`data/`, weights under `models/`.

## 2. A turn, end to end

The path of one spoken question, with the file that does each step.

1. **Hearing.** `audio/mic_stream.py` delivers 32 ms blocks on a PortAudio thread.
   `audio/speech_input.py` drops blocks while Jarvis plays (half-duplex, D-009), scores each with
   Silero (`vad_model.py`, `vad_hysteresis.py`), opens an utterance with pre-roll
   (`utterance_buffer.py`) and streams 0.5 s chunks to Parakeet on the `stt` thread
   (`streaming_transcriber.py`). It publishes `VadFrame`, `SpeechStarted`, `SpeechStopped` and raw
   `PartialTranscript`s.
2. **Following the owner.** `turns/turn_controller.py` subscribes to these events and hands them to
   `turns/utterance_tracker.py`. After 200 ms of silence the state is `user_paused`;
   `turns/pause_judge.py` asks `turns/end_of_turn_policy.py` every 100 ms for the silence it
   requires, from Smart Turn (`smart_turn_model.py`) and the pause features
   (`feature_extractor.py`: last raw token, question form, length, pitch, energy). A trailing
   filler or conjunction holds the floor (D-019).
3. **Commit.** `turns/commit_sequence.py` `CommitSequence.commit` enters `answer_speaking` and runs
   `voice()` as the current reply (`reply_runner.py`). `voice()` starts `SpeechInput.flush()` (the
   final transcript, corrected by `lexicon/lexicon_matcher.py`), `Responder.prepare()` (the turn's
   context, `brain/context_assembler.py`) and, once the user turn is written, `Responder.mind()`.
4. **The mind.** Once the final is in, `turns/turn_recorder.py` writes the user `TurnRecord` and
   `brain/responder.py` `Responder.mind(turn)` runs at commit. The owner's words go to the Opus
   session (`brain/responder_session.py`, effort medium, adaptive thinking, summarised display,
   D-042) with the `<jarvis-context>` block through the `UserPromptSubmit` hook and the
   `[hearing]` section of `brain/hearing_notes.py`; the previous turn's spoken record opens it. A
   plain greeting returns an empty answer. Past conversations enter only through recall above
   `brain/relevance_floor.py`.
5. **The voice.** `voice/voice.py` relays the mind's `AnswerUnit`s and `ThinkingParagraph`s
   through one long-lived Haiku session (role `voice`, `config/prompts/voice.md`);
   `voice/aside_gate.py` cuts excerpts from the thinking paragraphs, the session phrases each as a
   short first-person aside, `voice/aside_validator.py` checks it, and `voice/floor_clock.py`
   releases it into a silence. The first aside is the turn's first sound. After
   `voice.wait_after_s` (10 s) without an answer one request for more time plays. The first
   `AnswerUnit` ends the asides, and the session words every answer sentence too.
6. **Speech.** The voice yields `SpokenClause`s into `SpeechOutput.say`:
   `speech/pocket_tts_engine.py` synthesises each clause on the `tts` thread and
   `speech/audio_player.py` plays it.
7. **Recording.** `CommitSequence._record` writes the assistant turn: the asides and the answer as
   its text, the latency from the last word to the first audio, the injected memory ids and humour
   tags. `TurnLog` (`memory/turn_log.py`) stores it with its vector and read-back, and
   `TurnRecorded` goes out on the bus.
9. **Tasks.** When the mind calls `start_task` (`brain/jarvis_tools.py`), `workers/worker_pool.py`
   runs an Opus worker (`task_worker.py`) at the effort the mind chose; its `WorkerEvent` becomes a
   `SpeechProposal` that `turns/proposal_queue.py` and `proposal_gate.py` deliver once the owner
   is silent (`turns/interjection.py`).
10. **Memory.** The responder's lines roll inside one conversation; near 500,000 tokens a background
    handover (`voice/rolling_handover.py`, `brain/conversation_summarizer.py`) seeds a new session
    with a summary and the last 128,000 tokens (D-039); the voice session uses the same handover.
    Ten idle minutes end the conversation
    (`turns/conversation_clock.py`), the responder rotates to a clean session, and
    `sleep/maintenance_runner.py` runs the sleep ingest (`sleep/sleep_agent.py`, with remember
    markers resolved by `sleep/marker_resolver.py`), the lessons capture and the character
    appraisal over it.

A reply whose stream raises is logged and recorded as failed; a turn that spoke nothing stays
silent. Every reply returns the controller to `idle`.

Barge-in: an empty Enter publishes `StopRequested`; `turns/interruption.py` cuts the reply
(`ReplyRunner.cut`: stop playback, interrupt the mind). Speech while Jarvis holds
the floor and nothing plays goes to `turns/backchannel_guard.py` first; it and `BargeInDetector`
read words through `turns/barge_in_detector.py:words`.

## 3. The event bus

`bus/event_bus.py`: `publish(event)` on the loop, `publish_threadsafe(event)` from other threads,
`subscribe(*types, queue_size=None)` returning an async-iterable `Subscription` (bounded queue,
default 256, oldest dropped with one warning per minute). Matching is by `isinstance`. Every event
is a frozen pydantic model in `contracts/events/`, one per file, deriving from `Event` (`ts`).

| Event | Publisher | Subscribers |
|---|---|---|
| `VadFrame`, `SpeechStarted`, `SpeechStopped`, `PartialTranscript` | `SpeechInput` | `TurnController`; the UIs for partials and VAD |
| `FinalTranscript` | `SpeechInput.flush` | `HearingNotes` |
| `TurnStateChanged` | `TurnStateMachine` | `JarvisTui` |
| `TurnRecorded` | `TurnRecorder` | UIs, `MaintenanceRunner` (light-tier work), `TurnSignalDetector` |
| `UserTextSubmitted`, `StopRequested` | the UIs | `TurnController` |
| `WorkerEvent` | `WorkerPool` | `TurnController`, UIs, `MaintenanceRunner` |
| `ProposalResolved` | `ProposalQueue` | `MemoryStore`, `JarvisTui` |
| `ConversationStarted` | `ConversationClock` | `Heartbeat`, `JarvisTui` |
| `ConversationEnded` | `ConversationClock` | `Responder` (rotation), `Heartbeat`, `MaintenanceRunner` |
| `MaintenanceFinished` | `SleepAgent`, `LessonsConsolidator` | UIs |
| `HeartbeatTicked` | `Heartbeat` | UIs, `MaintenanceRunner` |
| `SdkRunRecorded` | `SdkSession` | `JarvisTui`, `JarvisApp` (the day's spend) |
| `ListeningChanged` | `Listening` | `JarvisTui` |
| `NameHeard` | `SpeechInput` | `Listening` |
| `HumanState`, `PresenceTransition`, `PresenceRollup` | `VisionService` (camera stage) | `MemoryStore`; `TurnController` for rollups |

The hot audio path uses direct awaited calls inside `turns/` (`flush`, `say`, `stop`, `respond`),
so one owner sequences everything that reaches the speaker. The bus carries perception,
lifecycle, worker results, UI input and bookkeeping.

## 4. Ports and adding a component

Ports are `typing.Protocol` classes in `contracts/ports/`, one per file, so components build and
test against each other with fakes.

| Port | Methods | Implemented by |
|---|---|---|
| `SpeechInputPort` | `set_muted`, `set_barge_in_mode`, `recent_audio`, `flush`, `abandon` | `SpeechInput` |
| `SpeechOutputPort` | `say`, `stop`, `is_playing`, `current_clause_text` | `SpeechOutput`, `TextSpeechOutput` |
| `FaceSourcePort` | `window`, `latest_state` | `VisionService` |
| `ResponderPort` | `prepare`, `mind`, `deliver`, `interrupt`, `last_humour_types` | `Responder` |
| `TaskPort` | `submit`, `running`, `cancel` | `WorkerPool` |
| `ProposalPort` | `propose_speech` | `TurnController` |
| `ListeningPort` | `muted`, `request_mute`, `set_owner_muted` | `Listening` |
| `VoicePort` | `speak`, `last_humour_types` | `Voice` |

Adding a component touches these places, each once:

1. `src/jarvis/<package>/`, one class per file named after it in snake case, and `__init__.py`
   exporting the composing class; `tests/<package>/test_<file>.py` beside each file.
2. Data crossing a boundary: a pydantic record or event in `contracts/records/` or
   `contracts/events/`, re-exported from `contracts/__init__.py`.
3. Settings: a section model in `config/<name>_config.py` with required fields, a field on
   `JarvisConfig`, and its values in `config/jarvis.yaml`, the one source of defaults.
4. Claude calls: one-shot passes through `ClaudeGateway.ask_once(role, prompt, system_prompt, cwd,
   max_budget_usd, effort=..., job_id=..., ...)`; long-lived sessions through
   `ClaudeGateway.open(role, effort, job_id, ...)`. A `Role` is added to `contracts/literals.py`,
   to `claude.roles` and `budget.daily_usd` in the YAML, and its working directory to `RUN_DIRS`
   in `app/preflight.py`; every cap a config key sized at ten times or
   more the measured normal cost (D-040), added to the tables of `tests/config/test_jarvis_config.py`;
   every reply parsed through `sdk/json_reply.py` with the failure logged and skipped. Prompts go in
   `config/prompts/<name>.md` and reach the CLI through `PromptLibrary.file(name)`.
5. Writes: through a store in `memory/` that reads back what it wrote (`memory/read_back.py`), a
   new write location in `Preflight.write_locations`, and a maintenance pass as a job in
   `MaintenanceJobs` that does its Claude calls first and commits through `MemoryStore.pass_scope`.
6. Wiring: in `app/jarvis_app.py`, with a start step and a shutdown step wrapped by `_attempt`
   (`sleep/maintenance_jobs.py`, beside `MaintenanceJobs.drain_end`).
7. The UI learns of it through bus events only.

## 5. Memory schema and ownership

One SQLite file, `data/jarvis.db` (WAL, sqlite-vec, FTS5), schema version 2 in
`memory/schema.sql`, migrated by `memory/migrator.py` with a verified snapshot (D-027). Every call
runs on the `db` thread through `Database.run(fn)`; `Database.transaction()` and
`MemoryStore.pass_scope(...)` make a pass one transaction.

| Tables | Written by | Notes |
|---|---|---|
| `memories`, `memory_vec`, `memory_fts` | `MemoryRepository.apply` only | kinds by author: `lessons` writes `preference` and `lesson`; `responder` adds `note` markers only; `sleep_agent` writes every other kind (episode, fact, stance, reflection, procedure, anticipation, sleep_log, gist). D-003, D-023, D-025 |
| `turns`, `turn_vec`, `turn_fts`, `lexicon_events`, `humour_attempts` | `TurnLog.append` | through `TurnRecorder` |
| `pauses` | `PauseLog` | through `PauseRecorder` |
| `conversations` | `ConversationStore` | `ingested_ts` and `captured_ts` stamped inside `pass_scope`; `pending_ingest` and `pending_capture` are the one pending queue |
| `worker_tasks` | `TaskStore` | `WorkerPool` |
| `sdk_runs` | `SdkRunLog` | every `SdkSession` |
| `proposals` | `ProposalStore` | `ProposalQueue` |
| `heartbeat_log` | `HeartbeatLog` | `Heartbeat`; ingested and gisted marks through `pass_scope` |
| `principle_revisions` | `RevisionLog` | the lessons consolidator through `pass_scope` |
| `lexicon_terms`, `lexicon_aliases`, `lexicon_revisions` | `LexiconStore` | the lexicon and its curator |
| `appraisals`, `predictions`, `turn_signals`, `traits`, `trait_revisions`, `personality_versions` | `PersonalityStore` | role `personality` only (D-029) |
| `presence_log`, `presence_rollup` | `PresenceStore` | camera stage |
| `kv` | `KvStore` | watermarks and stamps (`maintenance.last_long_ts`, `lexicon.through_ts`, ...) |

Rules: `MemoryRepository.apply` raises `ValueError` for a kind owned by another author (by op and by
the stored kind of each target) and for every malformed op; every store that writes memories,
turns, lexicon or personality rows reads them back column by column before the commit and raises
`LostWriteError` on a mismatch. A remember marker is visible to recall only inside its own
conversation and is resolved at conversation end into a placed memory or an open question
(ARCHITECTURE 3.13.1). Recall excludes gists, which have their own slot; every recalled item
carries the cosine its search produced, and the relevance floor keeps out past items below
cosine 0.68. Every memory carries `attrs.source`; `Retriever` multiplies `kind_weight` by the
`memory.source_weight` of that source, and `recall_deep` applies no source factor. A memory whose
source is in `memory.injection_scan.untrusted_sources` and whose text matches a configured
pattern is stored with `attrs.flagged` and a WARNING; recall and `SelfModel` leave out a flagged
memory and a stance whose evidence names one (D-056, D-057).

## 6. Claude sessions

Invariants (CLAUDE.md, `sdk/client_factory.py`): every session opens through `ClientFactory` with
`strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `setting_sources=[]`,
`--no-session-persistence`, `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`, CLAUDE.md files and attachments
off, `permission_mode="dontAsk"`, the four mutating built-ins disallowed, absolute paths for the
system prompt and working directory (a relative one raises), and `WikiConfinementHook` on every
read tool. Each `SdkSession` meters its runs into `sdk_runs` and publishes `SdkRunRecorded`;
`BudgetLedger` refuses a role past its daily cap and totals the day's spend across every role,
which the UI reads through `ClaudeGateway.spent_today()` on the configured `time.timezone` day.
Effort is fixed per client.

| Role | Model | Effort | Used by | Session cap key |
|---|---|---|---|---|
| `responder` | Opus | medium, adaptive thinking, summarised display, auto-compaction off | `ResponderSession` (the mind) | none |
| `voice` | Haiku | low, thinking off | `Voice` (the asides and every answer sentence) | `voice.max_budget_usd` |
| `worker` | Opus | low, medium or high per task | `TaskWorker` | `workers.max_budget_usd.<effort>` |
| `escalation` | Opus | high by default | `EscalationRunner` | `workers.escalation_budget_usd` |
| `sleep_agent` | Sonnet | medium; low for gist rewrites and the handover summary | `SleepAgent`, `DailyPass`, `GistLongPass`, `ConversationSummarizer` | `sleep.*_budget_usd`, `responder.summary_budget_usd`, `voice.summary_budget_usd` |
| `sleep_light` | Sonnet | low | `GistLightPass`, `LexiconCurator` | `sleep.gist_budget_usd`, `lexicon.curate_budget_usd` |
| `lessons` | Sonnet | low | `CapturePass` | `lessons.capture_budget_usd` |
| `heartbeat` | Sonnet | low | `WikiReadTick` | `heartbeat.max_budget_usd` |
| `verifier` | Haiku | low | `SentenceCheck`, the plays-along label of `AppraisePass` | `sleep.check_budget_usd`, `character.verify_budget_usd`, `character.appraise_budget_usd` |
| `personality` | Sonnet | low (appraise, duel, judge), medium (character pass, portrait) | `character/` passes | `character.*_budget_usd` |
| `probe` | Haiku | low | `ProbeSuite` answers | `character.probe_answer_budget_usd` |

Models come from `claude.roles`; daily caps from `budget.daily_usd`. Caps are runaway guards, and
tool-call caps with the repetition breaker of `sdk/tool_budget_hook.py` are the primary loop
guard (D-040). Tests replace the gateway with `tests/fakes/fake_gateway.py`.

## 7. Configuration and its readers

`JarvisConfig.load(defaults, override)` reads `config/jarvis.yaml` and merges the `--config` file
key by key; paths resolve to absolute paths against the working directory. The app passes each
section to the classes that read it:

| Section | Read by |
|---|---|
| `paths` | `cli.py`, `JarvisApp`, `Preflight`, `ModelFetcher`, `MemoryStore`, `ContextAssembler`, `BodyFacts`, `Brain`, `Lexicon`, the character, lessons and sleep passes for their run directories |
| `owner` | `PromptLibrary` (through `JarvisApp` and `Brain`), `ContextAssembler`, the voice, the sleep, lessons, character and lexicon code that names the owner |
| `words` | `TokenClassifier` (`hold_words`), `LexiconMatcher` and `AliasGuard` (`filler`), `BackchannelGuard` (`acknowledgment`), `PauseReplay` (`filler` and `conjunction`) |
| `claude` | `ClientFactory` (roles, `config_dir`), `Preflight`, `BodyFacts`, model names stored by passes |
| `audio` | `SpeechInput`, `HalfDuplex`, `BargeInDetector`, `HearingNotes` (`unsure_confidence`), `BodyFacts` |
| `listen` | `Listening`, `NameGate`, `SpeechInput` (the wake path) |
| `tts` | `SpeechOutput`, `TextSpeechOutput`, `ModelFetcher`, `BodyFacts` |
| `vision` | `JarvisApp` (always off from the CLI), `VisionService`, `GazeClassifier`, `BodyFacts` |
| `turns`, `turns.eot` | `TurnController` and its parts (`UtteranceTracker`, `PauseJudge`, `PauseRecorder`, `BackchannelGuard`, `ConversationClock`), `EndOfTurnPolicy`, `TurnCalibrator`, `PauseReplay`, `cli.py` (`--patient`); the hold and backchannel words come from `words` |
| `responder` | `ResponderSession`, `Responder` (handover thresholds, warm-up), `ContextAssembler` (budgets), `BodyFacts` (effort), `Brain` (summary cap) |
| `voice` | `Voice`, `VoiceSession` (effort, handover thresholds, caps), `VoiceStyle` (`style_items`), `AsideGate`, `FloorClock` (aside timings), `Brain` (validator word limits) |
| `workers` | `WorkerPool`, `TaskWorker`, `JarvisApp` (escalation cap) |
| `memory` | `Retriever`, `MemoryRepository`, `MemoryStore`, the gist passes, `DailyPass`, `ContextAssembler` (recall sizes, relevance floor), `BodyFacts` |
| `sleep` | `MaintenanceRunner`, `SleepAgent`, `DailyPass`, `JarvisApp` (gist and check caps) |
| `lexicon` | `Lexicon`, `LexiconMatcher`, `AliasGuard`, `LexiconCurator`, `ContextAssembler` (terms line); the filler words come from `words` |
| `character` | `Character` and its passes, `CharacterBlock`, `Personality`, `VoiceStyle` (through `Voice`), `ContextAssembler`, `JarvisApp` (weekly time, heartbeat weights) |
| `lessons` | `LessonsConsolidator`, `CapturePass`, `PromotionPolicy`, `SelfModel` |
| `heartbeat` | `Heartbeat`, `AdmissionPolicy`, `WikiReadTick`, `WikiTopics`, `ProposalGate`, `ProposalQueue`, `TurnController` |
| `budget` | `ClaudeGateway` through `BudgetLedger` |
| `usage` | `ClaudeGateway` (`probe`), `UsageGate` (the probe cadence and the two refusal lines) |
| `ui` | `TerminalUI`, `JarvisTui`, `LineUI` |
| `time` | `Personality` (`TimeSense`), `MemoryStore`, `SleepAgent`, `DailyPass`, `Accumulator`, `PortraitPass` |

## 8. Tests

- `tests/` mirrors `src/jarvis/`: `tests/<package>/test_<file>.py` tests
  `src/jarvis/<package>/<file>.py`. Test names are sentences of behaviour
  (`test_where_i_live_carries_the_folder_from_config`).
- `pytest-asyncio` runs in auto mode; async tests and fixtures need no decorator.
- Fakes: `tests/fakes/` holds `FakeClaudeGateway` (scripted sessions per role, records every
  `open`), `FakeSdkSession` (replays one message list per `ask`, honours `interrupt`),
  `FakeRunSink` and `FakeEmbedder`. Each package keeps its own `conftest.py`, `fakes.py` and
  `samples.py` (`tests/brain/fakes.py`, `tests/turns/fakes.py`, `tests/contracts/samples.py`, ...).
  Tests use synthetic audio and images only.
- Markers (`pyproject.toml`): `models` needs downloaded weights, `sdk` makes a live Claude call
  (the `test_live_*.py` files), `perf` is sensitive to machine load (the brain view's loop-delay
  test). `uv run pytest -q` deselects `models` and `sdk`; `-m sdk` and `-m models` run them.
- Configuration tests load the real `config/jarvis.yaml`; `tests/config/test_jarvis_config.py`
  holds the measured basis of every cap.
- The done gate is `uv run ruff check src tests` clean and `uv run pytest -q` green.

Known flaky tests: the database-thread checks
`tests/memory/test_database.py::test_close_after_a_failed_open_stops_the_db_thread`,
`tests/memory/test_database.py::test_close_twice_stops_the_db_thread`,
`tests/app/test_jarvis_app.py::test_database_open_failure_stops_the_db_thread` and
`tests/app/test_jarvis_app.py::test_failing_parallel_load_waits_for_speech_output_and_closes_it`
enumerate live threads by name; in a full run a thread of another test can still be alive at that
moment, and they fail occasionally there and pass alone and on rerun. The `perf` test of
`tests/ui/test_jarvis_tui.py` depends on machine load the same way.

## 9. Coding style as practised

The style rules are in `CLAUDE.md` (type hints, pydantic across boundaries, loguru, Google
docstrings, line length 100, ruff `E F I B UP N D`) and the `coding-skill` skill. In the code
itself:

- One class per file; module constants in upper case above the class; private module functions
  below it.
- Docstrings state the behaviour in the present tense, with `Args`, `Returns`, `Raises` and
  `Yields` where they help; the code carries no `#` comments.
- Dependencies arrive through the constructor, including time (`now`) and sleeping (`sleep`), so
  tests drive the clock.
- Validation sits at the boundary: config models with required fields and validators, pydantic
  records; downstream code trusts them. Model replies are the exception and are parsed
  defensively, logged and skipped on failure.
- `match` on message types; `loguru` with `{}` placeholders; `logger.exception` on a caught
  failure; shutdown steps wrapped one by one.
- Python 3.13 forms: `type` aliases, PEP 695 generics (`async def run[T](...)`).

From `src/jarvis/voice/floor_clock.py`:

```python
class FloorClock:
    """Jarvis's silence during one reply, and when a held line may break it.

    `watch()` samples `playing()`, and every sample that finds Jarvis playing moves the last
    sound to that time; the reply's start counts as a sound. A held line may play once nothing
    plays, the silence since the last sound reaches `aside_gap_s`, and at least `min_gap_s` has
    passed since the previous line began. A request for more time is due from `wait_after_s`
    after the reply's start. Times come from one monotonic clock.
    """

    def releases(self, now: float) -> bool:
        """Returns whether a held line may play at `now`."""
        config = self._config
        return (
            not self._playing()
            and now - self._last_sound >= config.aside_gap_s
            and (self._last_line is None or now - self._last_line >= config.min_gap_s)
        )
```

From `src/jarvis/sdk/claude_gateway.py`:

```python
    async def open(
        self, role: Role, effort: Effort, job_id: str, **option_kwargs: Any
    ) -> SdkSession:
        """Connects a client for `role` at `effort` and returns its session.

        Args:
            role: The role, which selects the model alias.
            effort: The effort level of the client.
            job_id: The job the session's runs are metered under.
            **option_kwargs: The keyword arguments of `ClientFactory.options`.

        Returns:
            The connected session.
        """
        client = ClaudeSDKClient(self._factory.options(role, effort, **option_kwargs))
        await client.connect()
        return SdkSession(client, role, job_id, self._sink, self._bus)
```

## 10. Where work stands

Round 2 is built: the Opus mind with the Haiku voice and narration (D-042), the rolling
handover (D-039), remember markers resolved in context, gists and the maintenance tiers with one
pending queue (D-023, D-024), the evolving character (D-029), lexicon learning from context
(D-021, D-022), read-back in every store, the startup write guard (D-043), caps as runaway guards
(D-040), the `soc_die` brain view (D-038, D-041) and the generic character text with "My body" and
"Where I live" (D-044). The last section of `research/PROGRESS.md`, "Where we left off", states
the current step (verification of WP25, Denis's hands-on test, a local commit on his yes) and the
known residuals. `docs/BACKLOG.md` lists every idea waiting for a later round, and
`docs/PLAN_ROUND2.md` the work packages of this one.

Places where the code and the decision records differ, as found at this writing:

- Voice user turns store no `utterance_id`, `raw_text` or `corrections`
  (`turns/turn_recorder.py` `voice_user`), so `lexicon_events` stays empty in voice use and the
  curator reads the corrected text as heard (D-021 keeps the raw text on every turn).
- D-034's per-pass caps (0.30, 0.10, 0.05 and others) are superseded by the D-040 values the
  config holds; D-024 predates the end drain at the head of the long and daily tiers.
- D-025 describes a note generalised into a lessons observation; the sleep ingest resolves markers
  into placed memories, and the lessons consolidator captures its own observations (D-059).
- D-029 says seeds retire only by the owner's edit; a `merge` decision of the character pass can
  retire a seed (`character/character_pass.py`). The "go back to how you were" revert has no
  caller (`Character.revert`). The probe gates `humour_match_target` and `attribution_target`
  are configured and unchecked, and no laughter detector exists.
- `lexicon.evidence_confidence` is configured and read by no code since the curator learns from
  context.
- The clip bank renders at start when enabled and no code plays a clip (D-005 keeps it off).
- Marker resolution, read-back in every store and the relevance floor have no entry in
  `docs/DECISIONS.md`.
