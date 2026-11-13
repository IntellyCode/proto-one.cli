# Jarvis codebase

This file is the map for a Claude session that continues Jarvis from the repository alone. It
names where things live, how a turn moves through the code, the contracts between components and
the conventions the code follows. `CLAUDE.md` holds the rules of the project and how it is
developed; `docs/ARCHITECTURE.md` holds every contract in detail; `docs/DECISIONS.md` holds the
choices by id (D-001 to D-090); `research/PROGRESS.md` ends with where work stands.

Read in this order: `CLAUDE.md`, `.claude/memory/MEMORY.md` and its files, the last section of
`research/PROGRESS.md`, this file, then the ARCHITECTURE section of the package you touch.

## 1. Package map

Source lives in `src/jarvis/<package>/`, one class per file, and each package's `__init__.py`
exports the one class that composes the rest.

| Package | Exports | Role |
|---|---|---|
| `app/` | `JarvisApp` | builds and wires every component; `Startup` (registered load steps, readiness per system, input opens on mind and voice `ready`), `Shutdown` (registered close steps in reverse order); `Preflight` (startup guard and the write list), `ModelFetcher`, `AppraisalQueue`; the Ctrl+R reload: `ReloadState` (the record handed to the next process), `ReloadStore` (`data/run/reload.json`, written atomically, taken once), `ReloadPreflight` (`uv sync` when `pyproject.toml` changed, then `import jarvis.cli` in an isolated interpreter), `ReloadWatch` (waits for idle, runs the check, ends on a pass, shows `Reload cancelled: <error>` on a failure) |
| `audio/` | `SpeechInput` | `load` (Parakeet, VAD) and `open` (microphone); utterances, `SpeechSegment` at each VAD stop edge, Parakeet partials and finals, the lexicon matcher on finals, the comma wake (`NameGate`, `MutedNameSearch`, `Listening`) |
| `brain/` | `Brain` | System 1: the `Responder` with its rolling handover, the `EarlyReply` started at the pause and adopted at the commit, `Exchange` and its `ExchangeRecorded`, the `Sentences` splitter, context assembly in paradigm lines, the relevance floor, body facts, the `jarvis` tools (`introduce`, `correct_speaker`, `forget_person` among them) |
| `voice/` | `Voice` | one `ReplyReader` over System 1's `AnswerUnit`s: one `SpokenClause` per sentence, the humour tags of the spoken clauses, and the time to the first clause |
| `reflection/` | `Reflector` | System 2: `RoomLog` (the conversation's lines with a cursor), `ThoughtQueue` (the `ThoughtPort` System 1 reads), `TaskRouting` (task ownership and subscriptions), `ReflectionTools` (`pass_thought`, `start_task`, `tasks`, `task_result`, `subscribe`, `recall_deep`), `Calibration` (the owner's rules and the bar), `ReflectionPrompt`, `ReflectionSession` (one Opus session per conversation), `ReflectionLoop` |
| `cores/` | `CoreNames` | the display names "Core 1", "Core 2", ... of running tasks: `assign(task_id)` takes the lowest free number, `free(task_id)` returns it, `snapshot` and `restore` carry the numbering through a reload; `app/jarvis_app.py` builds one and passes it to `WorkerPool`, whose events and records carry the name in `core`; the UI shows it and the mind sees task ids |
| `bus/` | `EventBus` | in-process typed events with bounded subscriptions |
| `character/` | `Character` | the evolving character layer: appraisals, duels, accumulation by stable wiki topic, the weekly character pass, probes, seeding, trait export |
| `cli.py` | `main` | the `jarvis` command and its subcommands |
| `config/` | `JarvisConfig` | one pydantic model per section of `config/jarvis.yaml` |
| `contracts/` | records, events, ports, literals | the data and interfaces shared across components; round 6 adds the record `Thought` (level, text, grounds, `as_of_turn_id`, `fate`, `created_ts`), the events `ThoughtPassed`, `ThoughtResolved` and `ExchangeRecorded`, the ports `ThoughtPort` (System 1's read side) and `ClauseSpeakerPort` (the speaking path), and the `started_by` field of `TaskRequest` and `WorkerTaskRecord`; round 4's `HandoverState`, `PeopleState`, `TrackState` and `TypedMode` stay |
| `heartbeat/` | `Heartbeat` | Jarvis's own reading between conversations: admission, page choice, the stable wiki topic of a page, the wiki-read tick |
| `ids.py` | `new_id` | prefixed ULIDs (`T-` turn, `M-` memory, `K-` task, ...) |
| `lessons/` | `LessonsConsolidator` | preferences and lessons from the owner's corrections, with promotion |
| `lexicon/` | `Lexicon` | shared terms and per-person aliases: matcher (shared terms plus the aliases of the people present), guard, seed, wiki harvest, the curator that learns from context |
| `memory/` | `MemoryStore` | the SQLite database, every store (`PersonStore`, `VoiceProfileStore`, `SpeakerCorrectionStore` included), `MemoryIndex`, the embedder, the retriever, read-back, the migrator |
| `people/` | `People` | who is speaking and who is present: `SpeakerEmbedder` (CAM++), `VoiceGallery`, `TrackAssigner`, `Roster`, `Enrolment`, `GuestRetention`, `SpeakerBands`, `SpeakerCorrector`, `SpeakerLabeller`, `SegmentSplitter` (cuts a segment into runs of one voice and embeds each; a `Run` in `run.py` holds its span in seconds and its embedding), `OwnerName` |
| `personality/` | `Personality` | the constitution (`core.md`), the character block, the self-model, time sense, the prompt library (`PARADIGM.md` parts) |
| `sdk/` | `ClaudeGateway` | every Claude session: options (`safe` or `auto` for workers), metering, budgets, the wiki confinement and tool budget hooks |
| `signals/` | `Signals` | the paradigm's line format: `SignalRenderer`, `SignalParser`, `ReplyReader` |
| `sleep/` | `SleepAgent` | the memory passes (ingest with marker resolution, person labels and the memory-ops query, gists, daily, `CorePass`, `IdentityPass`) and `MaintenanceRunner` |
| `speech/` | `SpeechOutput` | Pocket TTS, the two-lane player with its `PlaybackChanged` edges, the text-mode stand-in, `SpeechRouter` (implements `SpeechOutputPort`; sends each reply to the text output while `TypedMode.on` and to speech otherwise) |
| `turns/` | `TurnController` | System 1's turn layer: turn states, end of turn (word-free), `SpeakerRuns`, the commit sequence, `SpokenReply` with its steer cut, barge-in, backchannels, the proposal gate with its `[Task]` injection, thought routing to `steer` or the interjection, pause records, calibration |
| `ui/` | `TerminalUI` | the Textual brain view (the `soc_die` plate, `StatusBar` and `SystemsList`, the Brain, Transcript and Work pages) and the prompt_toolkit line UI |
| `vision/` | `VisionService` | the camera code of a later stage; built only by `JarvisApp(..., vision=True)`, which the CLI never passes (D-017) |
| `wiki/` | `WikiReader` | the one confined reader of wiki pages and their front matter |
| `workers/` | `WorkerPool` | Opus research tasks and single-item escalations |

Configuration and prompts live outside `src/`: `config/jarvis.yaml` (every default),
`config/local.yaml` (the owner's override, gitignored, passed with `--config`),
`config/personality/core.md` (the constitution, edited by the owner), `config/personality/probes.yaml`,
`config/lexicon.yaml` and `config/prompts/*.md` (one prompt per role, `{owner}` substituted by
`PromptLibrary`). `config/prompts/PARADIGM.md` holds the paradigm every prompt follows (a common
part, a mind part and a reflection part); `PromptLibrary` places the parts named in a prompt's
header before the prompt. Runtime state is under `data/`, weights under `models/`.

## 2. A turn, end to end

The path of one spoken question, with the file that does each step.

1. **Hearing.** `audio/mic_stream.py` delivers 32 ms blocks on a PortAudio thread.
   `audio/speech_input.py` drops blocks while Jarvis plays (half-duplex, D-009), scores each with
   Silero (`vad_model.py`, `vad_hysteresis.py`), opens an utterance with pre-roll
   (`utterance_buffer.py`) and streams 0.5 s chunks to Parakeet on the `stt` thread
   (`streaming_transcriber.py`). It publishes `VadFrame`, `SpeechStarted`, `SpeechStopped`, raw
   `PartialTranscript`s and, at each VAD stop edge, `SpeechSegment` (the segment's 16 kHz samples
   from `utterance_buffer.py`).
   `people/speaker_labeller.py` embeds each segment (`people/speaker_embedder.py`, CAM++), scores it
   against `people/voice_gallery.py`, places it on a track (`people/track_assigner.py`) and
   publishes `SpeakerLabelled` with the person or `Guest N` and the identity band.
2. **Following the speakers.** `turns/turn_controller.py` subscribes to these events and hands them to
   `turns/utterance_tracker.py`. After 200 ms of silence the state is `user_paused`;
   `turns/pause_judge.py` asks `turns/end_of_turn_policy.py` every 100 ms for the silence it
   requires, from Smart Turn (`smart_turn_model.py`) and the pause features
   (`feature_extractor.py`: closing punctuation mark, length, pitch, energy, rate). A low `p_end`
   holds the floor in `user_thinking`. At the pause onset `utterance_tracker.py` calls
   `Responder.anticipate` with the speaker runs of the partial (`turns/speaker_runs.py`); a
   resume calls `Responder.withdraw`.
3. **Commit.** `turns/commit_sequence.py` `CommitSequence.commit` enters `answer_speaking` and runs
   `voice()` as the current reply (`reply_runner.py`). `voice()` starts `SpeechInput.flush()` (the
   final transcript, corrected by `lexicon/lexicon_matcher.py`), and `Responder.mind()`, which
   assembles the turn's context (`ContextAssembler.for_turn`) and adopts the reply started at the
   pause when its words cover the committed words.
4. **System 1.** `turns/speaker_runs.py` splits the final into `Heard` runs and
   `turns/turn_recorder.py` writes one user `TurnRecord` per run with its `person_id`;
   `brain/responder.py` `Responder.mind(turn)` streams the answer. System 1 (role `responder`,
   Haiku at `responder.effort` medium, `brain/responder_session.py`, adaptive thinking,
   auto-compaction off) reads the turn as paradigm lines: `[Context]` lines of who is present and
   the identity bands, one speech line per run, `[Memory]`, `[Task]`, `[Hearing]`
   (`brain/hearing_notes.py`), `[Second thought]` and `[Background thought]`; the conversation's
   spoken record opens it. It replies `<|nothing|>` when the speech is meant for someone else.
   Past conversations enter only through recall above `brain/relevance_floor.py`; tier 1 and the
   index sit in the session prompt. `brain/exchange.py` publishes `ExchangeRecorded` with the
   reply's speech, context and `[Action]` lines when its generation ends.
5. **The voice.** `voice/voice.py` reads each `AnswerUnit` of the reply with
   `signals/reply_reader.py` and yields one `SpokenClause` per sentence, in arrival order.
6. **Speech.** `turns/spoken_reply.py` pumps the units into speech output:
   `speech/pocket_tts_engine.py` synthesises each clause on the `tts` thread and
   `speech/audio_player.py` plays it whole and publishes `PlaybackChanged` at the edges where
   samples reach the device. A steer from System 2 drops the units that wait, finishes the clause
   that plays, stops the audio at the boundary, and speaks the steered answer as the next
   utterance.
7. **Recording.** `CommitSequence._record` writes the assistant turn: the spoken words as its
   text, the latency from the last word to the first audio, the injected memory and thought ids,
   humour tags and `addressee_id`. `TurnLog` (`memory/turn_log.py`) stores it with its vector and
   read-back, and `TurnRecorded` goes out on the bus. A `<|nothing|>` reply writes no assistant
   turn.
8. **System 2.** `reflection/reflection_loop.py` starts a pass on `ExchangeRecorded`, sends the
   new room lines to `ReflectionSession` (role `reflect`, Opus at `reflection.effort` medium), and
   a `pass_thought` call stores the thought in `memory/thought_repository.py` and queues it in
   `reflection/thought_queue.py`. A second thought publishes `ThoughtPassed`; `turn_controller.py`
   steers the running reply (`Responder.steer` and `SpokenReply.steer`) or answers it through
   `turns/interjection.py` when nothing generates, and publishes `ThoughtResolved` with the fate.
   `ContextAssembler.for_turn` reads the queue through `ThoughtPort.take` for the next turn.
9. **Tasks.** When System 1 calls `start_task` (`brain/jarvis_tools.py`), `workers/worker_pool.py`
   runs an Opus worker (`task_worker.py`) at the effort it chose and with `started_by="quick"`;
   its `WorkerEvent` becomes a `SpeechProposal` whose injection is the `[Task]` line with its
   speech and detail whole, delivered once the owner is silent (`turns/interjection.py`), and
   System 1 answers it. `started_by="reflection"` marks a task of System 2, whose result starts
   its next pass.
10. **Memory.** The responder's lines roll inside one conversation; near 500,000 tokens a background
    handover (`sdk/rolling_handover.py`, `brain/conversation_summarizer.py`) seeds a new session
    with a summary and the last 128,000 tokens (D-039); the reflection session uses the same
    handover. Ten idle minutes end the conversation
    (`turns/conversation_clock.py`), the responder rotates to a clean session, temporary guests
    are forgotten (`people/enrolment.py`), and `sleep/maintenance_runner.py` runs the sleep ingest
    (`sleep/sleep_agent.py`, with remember markers resolved by `sleep/marker_resolver.py` and
    person labels validated by `sleep/person_labels.py`), the lessons capture and the character
    appraisal over it. The daily tier lists the guest retention job
    (`sleep/maintenance_jobs.py` `retire_guests`); `sleep/core_pass.py` (the core ranking) and
    `sleep/identity_pass.py` (the gallery and band refit) join it through the wave-4 wiring.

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
| `SpeechSegment` | `SpeechInput` (at each VAD stop edge), `MutedNameSearch` (the segment carrying a wake) | `SpeakerLabeller` |
| `SpeakerLabelled` | `SpeakerLabeller` | `JarvisTui`, `TranscriptPrinter`, `JarvisApp` (the lexicon's roster reload) |
| `PlaybackChanged` | `AudioPlayer`, `TextSpeechOutput` | `JarvisTui` (the SPEAKING state) |
| `SystemStatusChanged` | `Startup`, `Shutdown` | `JarvisTui` (the systems list and strip, the status bar) |
| `FinalTranscript` | `SpeechInput.flush` | `HearingNotes` |
| `TurnStateChanged` | `TurnStateMachine` | `JarvisTui` |
| `TurnRecorded` | `TurnRecorder` | UIs, `MaintenanceRunner` (light-tier work), `TurnSignalDetector`, `ReflectionLoop` (interrupted lines) |
| `ExchangeRecorded` | `Exchange` | `ReflectionLoop` (the pass trigger and the room log) |
| `ThoughtPassed` | `ThoughtQueue` | `TurnController` (a second thought steers or interjects) |
| `ThoughtResolved` | `TurnController`, `ThoughtQueue` | `ReflectionLoop` (the fate line on the next pass) |
| `UserTextSubmitted`, `StopRequested` | the UIs | `TurnController` |
| `WorkerEvent` | `WorkerPool` | `TurnController`, `ReflectionLoop` (subscriptions), UIs, `MaintenanceRunner` |
| `ProposalResolved` | `ProposalQueue` | `MemoryStore`, `JarvisTui` |
| `ConversationStarted` | `ConversationClock` | `Heartbeat`, `JarvisTui` |
| `ConversationEnded` | `ConversationClock` | `Responder` (rotation), `Heartbeat`, `MaintenanceRunner` |
| `MaintenanceFinished` | `SleepAgent`, `LessonsConsolidator` | UIs |
| `HeartbeatTicked` | `Heartbeat` | UIs, `MaintenanceRunner` |
| `SdkRunRecorded` | `SdkSession` | `JarvisTui` |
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
| `SpeechInputPort` | `load`, `open`, `set_muted`, `set_barge_in_mode`, `recent_audio`, `flush`, `abandon` | `SpeechInput` |
| `SpeakerEmbedderPort` | `embed` | `SpeakerEmbedder` |
| `PeoplePort` | `roster`, `introduce`, `forget_person`, `labels` | `People` |
| `SpeechOutputPort` | `say`, `stop`, `is_playing`, `current_clause_text` | `SpeechOutput`, `TextSpeechOutput` |
| `FaceSourcePort` | `window`, `latest_state` | `VisionService` |
| `ResponderPort` | `anticipate`, `withdraw`, `mind`, `inject`, `steer`, `interrupt`, `generating`, `voice`, `connection_line`, `last_injected_ids`, `last_humour_types` | `Responder` |
| `ClauseSpeakerPort` | `speak`, `last_humour_types` | `Voice` |
| `ThoughtPort` | `take`, `take_second` | `ThoughtQueue` |
| `TaskPort` | `submit`, `running`, `cancel`, `all` | `WorkerPool` |
| `ProposalPort` | `propose_speech` | `TurnController` |
| `ListeningPort` | `muted`, `request_mute`, `set_owner_muted` | `Listening` |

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
6. Wiring: in `app/jarvis_app.py`, with a load step registered under the system's name
   (`Startup.register(system, step, close)`, or `register_open` for a step that waits for the mind
   and the voice) and a close step registered with `Shutdown.register`; the registration publishes
   the system's `SystemStatusChanged` phases, which the UI lists. A step that fails is wrapped by
   `_attempt` (`sleep/maintenance_jobs.py`, beside `MaintenanceJobs.drain_end`).
7. The UI learns of it through bus events only.
8. Prompts: a prompt file opens with the header `---`, `paradigm: voice` or `paradigm: mind`,
   `---` to receive the matching part of `config/prompts/PARADIGM.md`; every rule is a positive
   statement (`tests/personality/test_prompt_phrasing.py` lists the reviewed exceptions); context
   builders write lines through `SignalRenderer`, and every model reply passes through
   `ReplyReader`.

## 5. Memory schema and ownership

One SQLite file, `data/jarvis.db` (WAL, sqlite-vec, FTS5), schema version 5 in
`memory/schema.sql`, migrated by `memory/migrator.py` with a verified snapshot (D-027). Every call
runs on the `db` thread through `Database.run(fn)`; `Database.transaction()` and
`MemoryStore.pass_scope(...)` make a pass one transaction.

| Tables | Written by | Notes |
|---|---|---|
| `memories`, `memory_vec`, `memory_fts` | `MemoryRepository.apply` only (`rank_core` writes `core_rank`) | `speaker_id`, `subject_id`, `visibility` and `core_rank` on every memory; kinds by author: `lessons` writes `preference` and `lesson`; `responder` adds `note` markers only; `sleep_agent` writes every other kind (episode, fact, stance, reflection, procedure, anticipation, sleep_log, gist). D-003, D-023, D-025 |
| `persons`, `person_names` | `PersonStore` | the owner is person `owner`; a permanent guest carries its `guest_number`; `People`, `Enrolment`, `GuestRetention` |
| `voice_profiles` | `VoiceProfileStore` | one stored voice per person: centroid and gallery embeddings as JSON; `VoiceGallery` |
| `speaker_corrections` | `SpeakerCorrectionStore` | one correction per segment, with its embedding; recorded by `SpeakerCorrector`, applied by `IdentityPass` |
| `turns`, `turn_vec`, `turn_fts`, `lexicon_events`, `humour_attempts` | `TurnLog.append` | through `TurnRecorder`; `turns.person_id` names the speaker of a user turn and `turns.addressee_id` the person an assistant turn answers |
| `pauses` | `PauseLog` | through `PauseRecorder` |
| `conversations` | `ConversationStore` | `ingested_ts` and `captured_ts` stamped inside `pass_scope`; `pending_ingest` and `pending_capture` are the one pending queue |
| `worker_tasks` | `TaskStore` | `WorkerPool`; `started_by` names the system that started the task, `quick` or `reflection` |
| `thoughts` | `ThoughtStore` | `ThoughtQueue`: one row per thought System 2 passed, with its level, grounds, `as_of_turn_id`, fate (`queued`, `voiced`, `declined`, `absorbed`, `expired`) and the owner's reaction (`outcome`, `target`) |
| `sdk_runs` | `SdkRunLog` | every `SdkSession` |
| `proposals` | `ProposalStore` | `ProposalQueue` |
| `heartbeat_log` | `HeartbeatLog` | `Heartbeat`; ingested and gisted marks through `pass_scope` |
| `principle_revisions` | `RevisionLog` | the lessons consolidator through `pass_scope` |
| `lexicon_terms`, `lexicon_aliases`, `lexicon_revisions` | `LexiconStore` | the lexicon and its curator; terms belong to person `shared`, each alias to the person whose speech produced it |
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
memory and a stance whose evidence names one (D-056, D-057). A memory with `visibility =
'private'` joins `Retriever`'s automatic recall when its subject is present with identity band
`known` or the turn names its subject (`PersonStore.names`); `recall_deep` reaches every memory
(D-073). Memory reaches the mind in four tiers (D-074): the core (`CorePass` ranks it within
`memory.core_budget_tokens`) and the index (`MemoryIndex`) in the session prompt, the matches of
each turn as `[Memory]`, and the archive through `recall_deep`.

## 6. Claude sessions

Invariants (CLAUDE.md, `sdk/client_factory.py`): every session opens through `ClientFactory` with
`strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `setting_sources=[]`,
`--no-session-persistence`, `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`, CLAUDE.md files and attachments
off, `permission_mode="dontAsk"`, the four mutating built-ins disallowed, absolute paths for the
system prompt and working directory (a relative one raises), and `WikiConfinementHook` on every
read tool. With `claude.permissions: auto` (a local config; the shipped default is `safe`) the
`worker` role opens with `setting_sources=["project"]`, `permission_mode="auto"`, the mutating
tools available and the project's CLAUDE.md files loaded; every other role keeps the `safe`
options, and `strict_mcp_config`, `ENABLE_CLAUDEAI_MCP_SERVERS=false` and `WikiConfinementHook`
hold in both modes (D-075). Each `SdkSession` meters its runs into `sdk_runs` and publishes
`SdkRunRecorded`; `BudgetLedger` refuses a role past its daily cap and totals the day's spend
across every role on the configured `time.timezone` day. The UI shows no spend. Effort is fixed
per client.

| Role | Model | Effort | Used by | Session cap key |
|---|---|---|---|---|
| `responder` | Haiku | medium, adaptive thinking, auto-compaction off | `ResponderSession` (System 1, mind and voice) | none |
| `reflect` | Opus | medium, adaptive thinking, auto-compaction off, wiki read tools | `ReflectionSession` (System 2) | none |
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
| `owner` | OWNER NAME (placeholder, written when the owner-name package lands): the readers of the owner's name and the config key |
| `words` | `LexiconMatcher` and `AliasGuard` (`filler`), `BackchannelGuard` (`acknowledgment`) |
| `people` | `Enrolment` (`owner_enrol_s`), `VoiceGallery` and `SpeakerBands` (`t_hi`, `t_lo`, `tie_margin`), `GuestRetention` (`guest_retention_days`) |
| `claude` | `ClientFactory` (roles, `config_dir`, `permissions`), `Preflight`, `BodyFacts`, model names stored by passes |
| `audio` | `SpeechInput`, `HalfDuplex`, `BargeInDetector`, `HearingNotes` (`unsure_confidence`), `BodyFacts` |
| `listen` | `Listening`, `NameGate`, `SpeechInput` (the wake path) |
| `tts` | `SpeechOutput`, `TextSpeechOutput`, `ModelFetcher`, `BodyFacts` |
| `vision` | `JarvisApp` (always off from the CLI), `VisionService`, `GazeClassifier`, `BodyFacts` |
| `turns`, `turns.eot` | `TurnController` and its parts (`UtteranceTracker`, `PauseJudge`, `PauseRecorder`, `BackchannelGuard`, `ConversationClock`), `EndOfTurnPolicy`, `TurnCalibrator`, `PauseReplay`, `cli.py` (`--patient`); the backchannel words come from `words` |
| `responder` | `ResponderSession`, `Responder` (handover thresholds, warm-up, connection line), `ContextAssembler` (budgets), `BodyFacts` (effort), `Brain` (summary cap) |
| `reflection` | `ReflectionSession` (effort, handover thresholds), `Calibration` (`bar_window`, `max_cases`), `ReflectionPrompt` |
| `workers` | `WorkerPool`, `TaskWorker`, `JarvisApp` (escalation cap) |
| `memory` | `Retriever`, `MemoryRepository`, `MemoryStore`, the gist passes, `DailyPass`, `CorePass` (`core_budget_tokens`), `ContextAssembler` (recall sizes, `recall_guard_items`, relevance floor), `BodyFacts` |
| `sleep` | `MaintenanceRunner`, `SleepAgent`, `DailyPass`, `JarvisApp` (gist and check caps) |
| `lexicon` | `Lexicon`, `LexiconMatcher`, `AliasGuard`, `LexiconCurator`, `ContextAssembler` (terms line); the filler words come from `words` |
| `character` | `Character` and its passes, `CharacterBlock`, `Personality`, `VoiceStyle` (through `Voice`), `ContextAssembler`, `JarvisApp` (weekly time, heartbeat weights) |
| `lessons` | `LessonsConsolidator`, `CapturePass`, `PromotionPolicy`, `SelfModel` |
| `heartbeat` | `Heartbeat`, `AdmissionPolicy`, `WikiReadTick`, `WikiTopics`, `ProposalGate`, `ProposalQueue`, `TurnController` |
| `budget` | `ClaudeGateway` through `BudgetLedger` |
| `usage` | `ClaudeGateway` (`probe`), `UsageGate` (the probe cadence and the two refusal lines) |
| `ui` | `TerminalUI`, `JarvisTui`, `StatusBar`, `LineUI` |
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
- Markers (`pyproject.toml`): `models` needs downloaded weights (Parakeet, VAD, Smart Turn,
  Pocket TTS, the embedder, the CAM++ speaker model in `tests/people/test_speaker_embedder.py`),
  `sdk` makes a live Claude call (the `test_live_*.py` files, among them
  `tests/turns/test_live_speaker_runs.py`), `perf` is sensitive to machine load (the brain
  view's loop-delay test). `uv run pytest -q` deselects `models`, `sdk` and `perf`; `-m sdk`,
  `-m models` and `-m perf` run them.
- `tests/personality/test_prompt_phrasing.py` scans every file of `config/prompts/` for negated
  rule phrasing and lists each reviewed exception; a new negation fails it.
- `tests/memory/round_2_schema.sql` is the round-2 schema the migration tests start from.
- Configuration tests load the real `config/jarvis.yaml`; `tests/config/test_jarvis_config.py`
  holds the measured basis of every cap.
- The done gate is `uv run ruff check src tests` clean and `uv run pytest -q` green.

### Voice harness

`tools/voice_harness.py` runs the real app in voice mode with real models and live Claude, the
microphone replaced by recorded audio and the speakers by a silent sink. `JarvisApp` takes
`input_stream` and `output_stream` factories (default `sounddevice.InputStream` and
`sounddevice.OutputStream`) and hands them to `SpeechInput` (through `MicStream`) and
`SpeechOutput` (through `AudioPlayer`). `tools/file_mic.py` (`FileMic`) delivers a waveform as
512-sample blocks in real time and then silence; `tools/silent_sink.py` (`SilentSink`) consumes
output blocks at playback speed; `tools/clip_script.py` (`ClipScript`) joins audio files and
silences into the waveform. `tools/timeline_recorder.py` notes bus events, clause starts and
playback edges; `tools/timeline_report.py` merges them with the log lines and the stored turns
into one table.

```
cp data/jarvis.db data/turn_calibration.json <scratch>/data/
uv run python -m tools.voice_harness --data-dir <scratch>/data \
    data/pause_audio/<a>.flac 0.4 data/pause_audio/<b>.flac 8 data/pause_audio/<c>.flac
```

Items are audio files and silences in seconds, in order; `--gap` separates files that follow each
other directly and `--lead` opens the session. A silence shorter than the end-of-turn window
produces a resume, a longer one a commit. After the last item the harness waits for the reply
to finish (`--tail` bounds the wait), sends Ctrl-D and prints and writes
`<data-dir>/harness/timeline.txt`: pause onsets (`pause_onset`), `clause` starts and ends,
`playback` edges, `speaker_labelled`, per-commit first-sound latency and the turn log. Without `--data-dir` the run uses the configured data directory.

### Other tools

- `tools/delivery_samples.py` renders the listening-test samples (E8) and the time-stretch timings
  (E9) into a chosen output directory and opens no audio device; the results are in
  `research/notes/delivery_samples.md` and `research/notes/expressive_tts.md`.
- `tools/tui_harness.py` drives the real TUI on the Textual pilot against fixed `UiSources`
  values and saves an SVG screenshot per `--step shot:<name>`; steps are `wait:<screen>`,
  `event:<name>` and `key:<keys>`, and the screens are the status words (loading, listening,
  hearing, holding, thinking, speaking, muted, closing). A run costs nothing and opens no device.
- `tools/run_dialogue.py` drives a scripted text conversation through the real app and records
  every stage into `<data-dir>/harness`; `tools/latency_report.py` prints the per-turn latency
  table of its `events.json`.

Known flaky tests: the database-thread checks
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

From `src/jarvis/voice/voice.py`:

```python
class Voice:
    """The speaking path of a turn: System 1's answer sentences, spoken as written.

    `speak()` reads each `AnswerUnit` with `ReplyReader` and yields it as a `SpokenClause` on the
    answer lane, one clause per sentence, in arrival order. A unit read as `<|nothing|>` stays
    silent. The humour tags of the run are kept in `last_humour_types`, in clause order, and the
    time from the start of `speak()` to the first clause is logged.
    """

    async def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]:
        """Yields each answer unit as a spoken clause on the answer lane."""
        self._humour = []
        started = self._now()
        first: float | None = None
        silent = 0
        async for unit in units:
            reply = self._reader.read(unit.text)
            if reply.nothing or not reply.text.strip():
                silent += 1
                continue
            self._humour += reply.humour
            if first is None:
                first = self._now() - started
            yield SpokenClause(text=reply.text, lane="answer")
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

Round 6 is built (`docs/PLAN_ROUND6.md` at commit fbcd6af; D-084 to D-090): Jarvis is one mind with two speeds.
System 1 is Haiku at medium effort as mind and voice, speaking every sentence it writes; System 2
is an Opus session that reads the room, reasons in silence and steers through `pass_thought`; task
results reach System 1 as `[Task]` injections; every judgement of language lives in a model's
prompt. Round 4 is built (`docs/PLAN.md` at commit fbcd6af; D-078 to D-083): the voice
keeps the mind's meaning through a prompt rule, the muted path transcribes whole sentences,
connection trouble surfaces within about 5 s, segments split by voice, typed input answers as
text, Ctrl+R reloads with the conversation kept and running tasks show as cores. Round 3 is
built. Round 2 gave the rolling handover (D-039), remember markers resolved in
context, gists and the maintenance tiers with one pending queue (D-023, D-024), the evolving
character (D-029), lexicon learning from context (D-021, D-022), read-back in every store, the
startup write guard (D-043), caps as runaway guards (D-040) and the `soc_die` brain view (D-038,
D-041). Round 3 adds the paradigm and the nothing token (D-065), the round-3 mind (D-062, D-066),
output that reaches the speaker whole (D-067), the comma wake (D-068), the word-free end of turn
(D-069), voice identification and people (D-064, D-071, D-072), per-person memory with privacy
(D-073), the memory tiers (D-074), auto mode
for workers (D-075), the three pages with the status bar (D-076) and the unchanged Pocket TTS
voice (D-077). The owner's name is learned by `people/owner_name.py` (OWNER NAME placeholder,
written when the owner-name package lands). The wave-4 wiring adds `CorePass` and `IdentityPass`
to the daily list of `app/jarvis_app.py`. The last section of `research/PROGRESS.md`, "Where we
left off", states the current step (Denis's hands-on test, a local commit on his yes) and the known
residuals. `docs/BACKLOG.md` lists every idea waiting for a later round; item 33 lists the code
that exists to carry round-2 data forward.

Places where the code and the decision records differ, as found at this writing:

- D-034's per-pass caps (0.30, 0.10, 0.05 and others) are superseded by the D-040 values the
  config holds; D-024 predates the end drain at the head of the long and daily tiers.
- D-025 describes a note generalised into a lessons observation; the sleep ingest resolves markers
  into placed memories, and the lessons consolidator captures its own observations (D-059).
- D-029 says seeds retire only by the owner's edit; a `merge` decision of the character pass can
  retire a seed (`character/character_pass.py`). The "go back to how you were" revert has no
  caller (`Character.revert`). The probe gates `humour_match_target` and `attribution_target`
  are configured and unchecked, and no laughter detector exists.
- `lessons.max_injected` and `lessons.max_injected_tokens` remain in `config/jarvis.yaml` while
  the self-model caps read them; the core tier of D-074 supersedes the fixed counts.
