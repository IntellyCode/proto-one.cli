# Jarvis codebase

This file is the map for a Claude session that continues Jarvis from the repository alone. It
names where things live, how a turn moves through the code, the contracts between components and
the conventions the code follows. `CLAUDE.md` holds the rules of the project and how it is
developed; `docs/ARCHITECTURE.md` holds every contract in detail; `docs/DECISIONS.md` holds the
choices by id (D-001 to D-440); `research/PROGRESS.md` ends with where work stands.

Read in this order: `CLAUDE.md`, `.claude/memory/MEMORY.md` and its files, the last section of
`research/PROGRESS.md`, this file, then the ARCHITECTURE section of the package you touch.

## 1. Package map

Source lives in `src/jarvis/<package>/`, one class per file, and each package's `__init__.py`
exports the one class that composes the rest.

| Package | Exports | Role |
|---|---|---|
| `app/` | `JarvisApp` | builds and wires every component: `JarvisApp.run` calls the builders in order on one `AppParts` (the components of one run, set in build order; the wiring lambdas read them at call time): `CoreBuilder` (the bus, memory, startup and shutdown, then round one and the gateway, lexicon and people), `WorkerBuilder` (the task worker and the pool), `MindBuilder` (the brain, the reflection, the character and their tools), `VoiceBuilder` (speech in and out, the terminal UI, then round two and the turn controller), `MaintenanceBuilder` (the maintenance tiers, their runner and the heartbeat), and `AppLifecycle` owns start, wait, reload and close (`RELOAD_CODE`, re-exported by `jarvis_app.py`); `Startup` (registered load steps, readiness per system, input opens on mind and voice `ready`), `Shutdown` (registered close steps in reverse order), `StatusPublisher` (each system's phase and the latest status of every system); `Preflight` (startup guard and the write list), `ModelFetcher` (pinned Hugging Face revisions and SHA-256 checks on direct downloads), `Initializer` (`jarvis init`: `ClaudeMdSection`, which appends the `## Messages from Jarvis` section to a `CLAUDE.md` once, then `core.md` from a preset, the probe set through `ProbeWriter`, the preset's name aliases through `NameAliases` and the seed traits through `CharacterSeeder`; a second run changes nothing), `AppraisalQueue`, `TaskPresence` (whether the owner is present for the running task), `OwnerAsk` (whether the owner's latest turn follows a task's latest show in the open conversation); the Ctrl+R reload: `ReloadState` (the record handed to the next process), `ReloadStore` (`data/run/reload.json`, written atomically, taken once), `ReloadPreflight` (`uv sync` when `pyproject.toml` changed, then `import jarvis.cli` in an isolated interpreter), `ReloadWatch` (waits for idle, runs the check, ends on a pass, shows `Reload cancelled: <error>` on a failure), `ReloadTrigger` (races the keyboard's reload request with System 1's `reload` tool), `SelfTools` (the `reload` tool), `LoopWatch` (a daemon thread that appends every thread's stack to `data/logs/stalls.log` when the event loop stands still past `turns.loop_stall_s`, one dump per stall, and logs the resume) |
| `audio/` | `SpeechInput` | `load` (Parakeet, VAD) and `open` (microphone); utterances, `SpeechSegment` at each VAD stop edge, Parakeet partials and finals (a partial carries the end of the audio it covers), the lexicon matcher on finals and the tail correction over `AudioConfig.partial_tail_words` words, the comma wake (`NameGate`, `MutedNameSearch`, `Listening`; `Transcription`, the mode that pastes each piece the utterance tracker builds through `TextTyper.transcribe` with a trailing space, or collects it on the clipboard where no editable field holds the focus, while Jarvis is muted and the speech input takes the ordinary path), echo cancellation and the voice interrupt (while playback is guarded by echo cancellation the cleaned blocks take the ordinary path; speech that passes `ForegroundGate` for `audio.barge_in_ms` publishes `VoiceBargeIn`, with the VAD state cleared at each span start; `DuplexAudio` runs speaker and microphone in the audio helper (`Helper` on `jarvis.audio.audio_helper`, its stderr in `data/logs/audio.log`: one duplex stream whose callback work `DuplexChild` does, with the playback, the resamplers, the canceller and the timing checks, or, on devices that refuse a shared stream, an output and an input stream whose callbacks `TwoStreamChild` runs, aligned through `PlaybackReference` by PortAudio's timestamps; `StreamGuard` reports a stream that ends early; three `SampleRing`s in shared memory carry the played samples to the helper and the 10 ms frame records and the timing anomalies back, and the helper's reader thread in the main process wakes on the helper's wake byte, feeds `EchoSpans`, delivers the microphone blocks and runs the player's callback until the play ring holds `LEAD_S` (0.1 s) ahead of the speaker; a crashed helper restarts on the same rings and continues at their positions) and cleans each microphone block against the block played in the same callback, `EchoCanceller` runs one livekit module for the run with AEC3 set by `audio.echo_cancel` and noise suppression by `audio.noise_suppression` (off), `EchoSpans` groups its blocks into one span per reply (a span ends after 1.5 s of all-zero reference reads and when the stream stops) and logs one INFO line per span with the decibels removed and the dropouts, `EchoSpan` builds the line and `EchoDump` saves each span's microphone, reference and cleaned audio under `data/echo_dumps/` when `audio.echo_dump` is on, the audio callback handing it the block lists and its thread joining and writing them) |
| `brain/` | `Brain` | System 1: the `Responder` with its rolling handover, `Reply` (one generation: `listening` while it answers the pieces of an utterance, `live` once `mind` releases it or from the start), `Piece` (the words said since the previous piece, waiting for the session), `SaidLine` (one `[Said aloud]` line a cut query wrote, set to what was heard), `Exchange` and its `ExchangeRecorded`, the `Sentences` splitter, context assembly in paradigm lines, `CoreLayers` (the enclave, the learned core and the memory map every session shares), the relevance floor, body facts, the task brief with its recalled places, `TaskAdmission` (the folder and write scope of a requested task), `OwnerTurn` (whether a turn is the owner's own, and whether he is present in the open conversation), `ApprovalGate` (the staged sends and deletes, one presented at a time, the owner's yes on the latest user turn after the read-back, judged in the `automation.confirm` mode (`general` or `strict`), the expiry tick, an unheard question offered once more, and `end_task` removing a stopped or relaunched task's actions), `StagedAction` (one staged action with its read-back, the turn that spoke its question and whether its question was offered once more), `TaskOrigin` (where a task request comes from), `TaskTools` (the task tools both selves serve), `DayLines` (`[Last time]`, `[Today]` and `[Briefing ready]` on a conversation's first turn), `Provenance` (the sources behind a belief), `MemoryTools` (`recall_about`, `forget`, `restore_memory`, `correct_memory`, `unpin`, `off_record`, `trace`), the `jarvis` tools (`introduce`, `correct_speaker`, `forget_person` among them) |
| `voice/` | `Voice` | one `ReplyReader` over System 1's `AnswerUnit`s: one `SpokenClause` per sentence, the humour tags of the spoken clauses, and the time to the first clause |
| `reflection/` | `Reflector` | System 2: `RoomLog` (the conversation's lines with a cursor), `ThoughtQueue` (the `ThoughtPort` System 1 reads), `TaskRouting` (task ownership, subscriptions, worker notices and the last step of each running task), `ReflectionTools` (`pass_thought`, `start_task`, `tasks`, `task_result`, `message_task`, `cancel_task`, `relaunch_task`, `subscribe`, `recall_deep`), `Calibration` (the owner's rules and the bar), `ReflectionPrompt`, `ReflectionSession` (one Opus session per conversation), `ReflectionLoop` |
| `cores/` | `CoreNames` | the display names "Core 1", "Core 2", ... of the run's tasks: `assign(task_id)` takes the lowest free number and the task keeps it for the run, `free(task_id)` returns the number of a refused task, `snapshot` and `restore` carry the numbering through a reload; `app/core_builder.py` builds one and `app/worker_builder.py` passes it to `WorkerPool`, whose events and records carry the name in `core`; the UI shows it and the mind sees task ids |
| `bus/` | `EventBus` | in-process typed events with bounded subscriptions: at the bound a `Subscription` drops its oldest lossy event (telemetry: `VadFrame`, `PartialTranscript`, `HumanState`, `WorkerStream`) and holds every control event |
| `character/` | `Character` | the evolving character layer: appraisals, duels, accumulation by stable wiki topic, the weekly character pass split into `CandidatePrompts`, `CandidateDecider`, `DecisionGate` and `TraitReviser` with `DUEL_FAMILIES` in `consistency_check.py`, probes, `ProbeWriter` (the probe set of `core.md`, keyed by its hash), seeding (`CharacterSeeder`, six to ten traits read from the essay by a Sonnet pass, once per hash of `core.md`), trait export |
| `cli.py` | `main` | the `jarvis` command and its subcommands |
| `config/` | `JarvisConfig` | one pydantic model per section of `config/jarvis.yaml` (`LoggingConfig` sets the log level) |
| `contracts/` | records, events, ports, literals | the data and interfaces shared across components; round 4's `HandoverState`, `PeopleState`, `TrackState` and `TypedMode` stay; round 6 adds the record `Thought` (level, text, grounds, `as_of_turn_id`, `fate`, `created_ts`), the events `ThoughtPassed`, `ThoughtResolved` and `ExchangeRecorded`, the ports `ThoughtPort` (System 1's read side) and `ClauseSpeakerPort` (the speaking path), and the `started_by` field of `TaskRequest` and `WorkerTaskRecord`; round 7 adds the record `SpeakerCorrection` (the correction of who spoke one segment), plan F's records `Briefing` and `WaitingFinding`, the events `OffRecordChanged` and `TraceShown`, the `off_record` field of `TurnRecord`, the `night` intention, the tags `Last time`, `Today` and `Briefing ready`, and `FindingSource`; round 8 adds the record `TaskMessage` (one message a background task received after its brief, with its `sender`) and the literal `TaskMessageSender` (`owner` or `quick`) |
| `findings/` | `FindingShelf` | findings that wait for their moment: `FindingStore` (the `waiting_findings` table), `FindingShelf` (`keep` with an embedding and the interest half-life, `lines` of the findings whose cosine reaches `findings.min_cosine`, `waiting` for the owner's question), `FindingTools` (`waiting_thoughts`) |
| `heartbeat/` | `Heartbeat` | Jarvis's own reading between conversations: admission, the read starts of a tick, the read tick that chooses, predicts and reads, the stable wiki topic of a page (`WikiFacts` holds a page's front matter, title, tags and body); a `worth_saying` finding below the speak bar goes to the finding shelf |
| `helpers/` | `Helper` | the toolkit of Jarvis's helper processes: `Helper` keeps one `python -m <module>` child alive across runs (first `start` raises `HelperError`; an unplanned exit restarts it on the reader thread; the third exit within 60 s stops it with one ERROR and `on_failed`), `HelperProcess` runs one child (spec line on stdin, ready line on stdout within `READY_S`, one reader thread for events and the optional wake pipe, `close` by closing stdin), `HelperChannel` is the child's side (spec, `ready`, `failed`, `event`, `error`, `wake`, `wait_closed`; standard library only), `SampleRing` is the shared-memory ring of a helper that streams; the hot-key helper and the audio helper use it |
| `hotkeys/` | `GlobalKeys` | `GlobalKeys` runs the hot-key helper (`Helper` on `hotkey_host`; its spec lists each key's name, Carbon modifiers and key code, parsed from `KeyCombo` in the main process; the host is `ctypes` and Carbon only, `CarbonHotKeys` registers each key through `RegisterEventHotKey`, exclusive, by virtual key code, and `run` enters `RunApplicationEventLoop`) and turns its `key` events into `StopRequested(source="hotkey")` and `MuteToggleRequested`. A registration status other than `noErr` logs a WARNING naming the key; a failed or stopped helper reaches the status bar through `Startup.fail`. `TerminalUI` starts it in `run`, where the helper launches in the background, and ends it in `close`, in both UIs; `JarvisTui` runs `action_toggle_mute` on `MuteToggleRequested`. `ui/layout_keys.py` and `ui/system_layouts.py` bind the TUI's mute key to the characters of the physical M key in every enabled layout (`UCKeyTranslate`). |
| `ids.py` | `new_id` | prefixed ULIDs (`T-` turn, `M-` memory, `K-` task, ...) |
| `intentions/` | `Intentions` | what Jarvis holds to do later: `IntentionStore` (the `intentions` table), `IntentionClock` (due clock intentions proposed as `intention` speech proposals and closed as done once delivered, a missed one stating its original time), `IntentionTools` (`hold_intention`, `list_intentions`, `drop_intention`); `lines` gives System 2 the open cue intentions of a pass |
| `lessons/` | `LessonsConsolidator` | preferences and lessons from the owner's corrections, with promotion: the `CapturePass`, the `RuleWriter` that holds `revise` and `promote`, the `ObservationGroups` that group close observations, `LessonsNightlyPass` (recurring observations into inferred candidates, principles into their general wording) and `LessonsWeeklyPass` (reword, add example, merge, split, retire), with the reply models `CandidateDraft`, `PrincipleText`, `RuleEscalation`, `NightlyReply`, `RuleDecision` and `WeeklyReply`; `OpusEscalation` (one flagged item to Opus, shared by the nightly and weekly passes), `PassCost` (a pass's summed cost), `RuleAttrs` (a rule's or observation's attributes as a typed record that stores its keys in their given order), `RuleDecisionWriter` (the weekly pass's writes, one method per decision op) |
| `lexicon/` | `Lexicon` | shared terms and per-person aliases: matcher (shared terms plus the aliases of the people present), guard, seed, wiki harvest, `NameAliases` (a preset's mishearings of the assistant's name as active aliases), the curator that learns from context (`HeardTurn`, `CurationState`, `AliasLifecycle`, `CurationQuery`, `CurationApplier`), and `word_sources` (the dictionary and vocabulary key sets, read once per process) |
| `mac/` | `Mac` | the owner's Mac apps: `OsaRunner` (one script, its timeout and its errors), `AppLauncher`, `FocusKeeper`, the Calendar and Reminders books through EventKit (`EventStore`, `ReminderBook`, `ReminderFlags`, `CalendarBook`), Mail through JXA (`MailApp`, `MailReader`, `MailEditor` (`is_trash`), `MailSender`), the players (`PlayerRemote`, `MusicLibrary`, `SpotifyRemote`), `ChromeOpener`, Safari through JXA (`SafariApp` (tabs named `window:tab`, page text, page JavaScript, opening into Jarvis's own window in the background, navigating, closing), `SafariPage` (find, links, click, fill, submit and scroll as fixed page functions with a JSON query), `SafariBookmarks` (`Bookmarks.plist`, open with Full Disk Access), `SafariTab`), the screen set (`WindowFinder` and `ScreenShot` (the screen look), `TextTyper` (the front window's app read through Quartz and checked by name, the text put in by Command-V posted as Quartz keyboard events, or typed in chunks posted to a Chromium browser's process, while that app holds the front, and the clipboard fill of `copy_text`, behind one gate), `Clipboard`, `ScreenTools` (`look_at_screen` with each look logged, `type_text`, `copy_text`, System 1's `type_text` into the app in front through `TextTyper.put_front` and its `copy_text`; `TextTyper.transcribe` holds a piece back only where Accessibility reports a clear non-text focus, and `view()`, the front window with its note for each message to the screen task) (`MacTools.screen_tools()` serves them to the screen task alone, and `MacTools.screen_view()` its view)), the per-app tool classes (`RemindersTools`, `CalendarTools`, `MailTools`, `MusicTools`, `SpotifyTools`, `SafariTools` (submits, clicks on weighty words or POST forms, closing tabs outside Jarvis's window and JavaScript staged for the owner's yes)), and `Mac`/`MacTools` composing them, `Mac` taking `readable` for the read rules of a task's mail attachment; `tool_reply` answers a tool's errors as text; records `CalendarEvent`, `ReminderItem`, `MailHeader`, `NowPlaying`, `Recurrence` |
| `memory/` | `MemoryStore` | the SQLite database, every store (`PersonStore`, `VoiceProfileStore` and `SpeakerCorrectionStore` included; `TaskMessageLog` keeps the `task_messages` table and each message's sender), `MemoryIndex`, the embedder, the retriever (`SearchHit`; `about` for a person behind the privacy gate, and the forgotten-memory and off-record filters), `kept_turns` (the one SQL condition on a kept turn), the embedder's memo of the latest 512 prefixed texts, the conversation `TurnLog.conversation` serves from memory while no pass transaction is open, `GuestLetters` (the guest letters of a rendered transcript), `ScanHit`, read-back, the migrator; `MemoryRepository` holds `forget`, `restore`, `correct`, `set_pin`, `about`, `created_since` and `episode_of`, and `TurnLog` reads kept turns through `on_record`, `since` and `answered_since`, names the turns memory leaves out through `withheld`, and marks a turn spoken off the record through `set_off_record` |
| `night/` | `Night` | night questions and the morning briefing: `BriefingStore` (the `briefings` table), `NightRunner` (one read-only research worker per night question, held until asked; a service loop waits for them or for the end of quiet hours), `BriefingWriter` (the day's facts in order), `NightTools` (`sleep_on`, `briefing`), `Night` (`pursue`, `run`, `ready`, `tools`) |
| `panel/` | `PanelClient` | the floating panel: `PanelCommand` and `PanelEvent` (the JSON lines of the helper protocol), `PanelClient` (starts the helper on the first show, sends each command with its seq, matches the answer within `show.ack_s`, restarts a helper that crashed or hung, passes the owner's close back, reports a ready helper through `running`, and lets its commands wait for their answers side by side), `panel_frame`, `clamp_frame`, `fit_frame`, `free_slot` and `camera_place` (a new panel's place and cascade slot on the screen, a stored frame fitted onto the current screens, a page or picture panel taking the size of its content within the visible frame, and a model's camera), `rect_tuple` (an AppKit rectangle as four floats), `allowed` (whether a page may load a URL), the helper's own classes `FloatingPanel` (Esc and the close button report the owner's close), `LocalOnly` (navigation inside the page's folder, and the measure of a finished page handed to the host through `on_size`), `PanelContent` (a web view for pages and pictures over a data store in memory, the WebKit feature switches of `OFF_FEATURES`, a scene view for models), `PanelHost` (the helper's run loop, its ops `show`, `release` and `quit`, and its content-rule store under `data/panel/rules`, opening a panel at the config's share of the screen and aspect ratio, scaling pages and pictures with the window and giving a picture panel the picture's ratio, dropping the view of a panel that is put away or closed, reporting its content rectangle when it leaves the screen) and its entry `main` |
| `people/` | `People` | who is speaking and who is present: `SpeakerEmbedder` (CAM++), `VoiceGallery` (per-person floors and the recognised person; a profile holds 40 clips, and a full profile replaces the clip farthest from its centroid), `TrackAssigner` (recognised runs, the merge veto, per-person assignment), `Roster`, `Enrolment` (temporary guests for one conversation, `introduce`, `forget`), `SpeakerBands` (global and per-person thresholds), `SpeakerCorrector` (records a correction and moves the turns and their clips between existing people), `SpeakerLabeller`, `SegmentSplitter` (embeds the audio of one sentence as one `Run`, which `run.py` defines with its span in seconds and its embedding), `OwnerName` |
| `places/` | `PlaceBook` | where things are: `PlaceStore` (the `places` table), `PlaceBook` (`find` by words and meaning with a disk check, `brief` for a worker's `[Context]` lines, `follow` over finished worker answers, `survey_if_empty` for a folder's first start), `PlaceTools` (`remember_place`, `find_place`) |
| `personality/` | `Personality` | the constitution (`core.md`, one essay, `{owner}` and `{name}` filled at each read), `Preset` (a preset under `config/presets/`: aliases and essay), the character block, the self-model, time sense, the prompt library (`PARADIGM.md` parts) |
| `sdk/` | `ClaudeGateway` | every Claude session: options (`safe` or `auto` for workers), `ClientFactory` (read and write roots, deny patterns, the settings file, the task's model, persisted and resumed sessions, the query echo, the worker MCP server, the loop guard), `FolderPolicyHook` (reads, writes and credential paths bounded), `RepeatBreakerHook` (a run of identical calls ends), `ChromeHook` (opens Chrome before the first browser call), `WorkerPolicy` (the settings file with the deny rules, the trusted folders and the sandbox key), `ReadCheck` (whether a session may read a path, answered by the read rules of its `FolderPolicyHook`), `PromptEcho` (the CLI took up one query), `OneShot` (one question in a fresh session, the prompt file rendered at each ask, its reply parsed into a model; every one-shot pass asks through it), metering, tool results as `ToolOutcome`, budgets |
| `signals/` | — | the paradigm's line format: `SignalRenderer`, `SignalParser`, `ReplyReader` |
| `show/` | `Show` | what workers show and what the owner keeps: `ShownPanel` (one task's panel state, `frame` for the content rectangle the helper reported when the panel last left the screen), `ShowFolder` (the content folders under `data/show/`, one self-contained file each, a viewer page beside a picture, and `restore` putting the earlier files back), `PanelStore` (the `panel.json` beside each task's content), `Artifact` and `ArtifactStore` (the folders and manifests under `data/artifacts/`, staged saves), `ShowTools` (`show`, `close_panel`, `reopen_panel` and `clear_panel` for a worker; `reopen_panel` and `close_panel` for System 1), `ArtifactTools` (`save_artifact`, `list_artifacts`, `open_artifact`), `Show` composing them over a `PanelClient` |
| `sleep/` | `SleepAgent` | the memory passes (ingest with marker resolution, person labels and the memory-ops query through `IngestPrompts`, `MemoryOpBuilder`, `ContestSelector`, `DecisionApplier` and `FaithfulnessCheck`; `ContestedDraft`; `SpeakerFixDraft` for a corrected speaker and `TurnSpeakerFix` for a moved turn; gists, daily, `UsePass` (counts the uses of the turns answered aloud), `CorePass`, `IdentityPass`) and `MaintenanceRunner` (its tiers by slot, each job recorded by name) |
| `speech/` | `SpeechOutput` | Pocket TTS, the two-lane player with its `PlaybackChanged` edges and per-clause `ClauseState`, `utterance_cut` (the cut of an utterance from its clauses' states), `WindowedPass` (transcribes long audio in consecutive windows joined on the utterance clock), `Cues` (the on sound, `listen.wake_sound`, and the off sound, `listen.off_sound` or the on sound a minor third lower, played at the owner's switches), the text-mode stand-in `TextSpeechOutput` (the live area shows each clause as it arrives; the writer receives the whole reply as one entry), `SpeechRouter` (implements `SpeechOutputPort`; `say` is the one show-or-speak switch, handing each reply to `TextSpeechOutput` while `TypedMode.on` and to Pocket TTS on a spoken turn) |
| `turns/` | `TurnController` | System 1's turn layer: turn states, end of turn (word-free), `SpeakerRuns` (its vectorized nearest-label pass), `final_slice.py` (`final_since`, the words of a transcript after a time), the commit sequence that writes the words said since the last act turn as the committed turn, passes the VAD stop time to `Responder.mind`, which releases the listening reply, and leaves held items for the idle reply, `SpokenReply` with its steer cut, its segment state and `resolve` (the fates of its steered thoughts), `drop_answer_units` (`answer_queue.py`, the drain both halves of the reply share), `WordCut` (the word boundary of the playing clause and the wait for it), the cut-in for a second thought while speech plays with the steer taken first while System 1 generates, barge-in, the backchannel guard's timing with the owner's complete words steering a generating reply as an `owner_words` injection, the proposal gate with its `[Task]` injection, thought routing to the cut-in, `steer` or the interjection, `OffRecord` (the conversation's off-the-record state, published as `OffRecordChanged`), pause records, calibration; a typed answer records its assistant turn on the text channel |
| `ui/` | `TerminalUI` | the Textual brain view (the `soc_die` plate, `StatusBar` with its audio, mind and hands slots from `MindActivity` and the audio state, the Brain, Transcript and Work pages; `WorkerPicker` lists every worker with its `WorkerDigest` paragraph, and Enter, a click or a double-click opens `WorkerFeedView`, the live worker view) and the prompt_toolkit line UI |
| `vision/` | `VisionService` | the camera code of a later stage; built only by `JarvisApp(..., vision=True)` through `MindBuilder`, which the CLI leaves off (D-017); `VisionModelFiles` downloads its three files and checks each against its SHA-256 |
| `wiki/` | `WikiReader` | the one confined reader of wiki pages and their front matter |
| `workers/` | `WorkerPool` | outward-facing tasks and single-item escalations, each task temporary or a persistent companion: `WorkerPool` (task lifecycle, one round at a time, messages, answers, relaunch, held results (a held result's session stays open up to `workers.held_close_s`), `steer` for the owner's words, `note` for a line in a task's inbox, `on_end` for a task whose session closes, `on_relaunch` for a relaunch of a started task; a companion's round ends `waiting`, its task ends quiet through `_retire` with an event whose `quiet` is true, `companions()` lists the living persistent records oldest first, `adopt` gives a companion carried by a reload its core and warms it, and `close(end=…)` ends the companions at a full shutdown), `TaskWorker` (rounds, steps, workspace, the `think` tool, `read_check` for the read rules of a task's open session, and for a companion one `RollingHandover` over the config's four numbers with `warm`, `snapshot`, `restore` and `drop`), `WorkerSession` (the persisted session, its rounds and `PromptEcho` count), `WorkerOptions` (one session's gateway keywords), `StepLine` (one line per tool call), `WorkerSupervisor` (quiet stretches), `WorkerQuestions` (a worker's questions, answered through the pool's message port), `EvidenceCheck` (quotes against their files), `WorkerFeed` (the stream ring the worker view reads), `ResultLine` (a tool result in compact form), `EscalationRunner` |
| `sessions/` | `Sessions` | the bridge to the owner's Claude Code sessions: `SessionRegistry` (the live sessions of the owner's terminal and editor clients from the registry files, every Agent SDK entrypoint left out), `SessionTranscript` (final reports and arrival of a sent line), `SessionMessenger` (writes a line headed `Message from Jarvis, for <owner>:` to a session's socket), `SessionWatcher` (`arm` after a message, `watch` for any session; publishes `SessionFinished` on busy to idle and `SessionBridgeFault` once per distinct cause), `SessionTools` (read tools `list_sessions`, `read_session` and `watch_session`; send tools `message_session` and `interrupt_session`, which send at once on the owner's own turn and otherwise wait for his yes to a read-back through `OwnerTurn.confirmation`), with `RegistryEntry`, `ProcessCheck`, `TranscriptLine` and `SessionFormatError`; `MindBuilder` builds it when `sessions.enabled`, gives System 1 every tool and System 2 the read tools, `AppLifecycle` runs it |
| `skills/` | `Skills` | the owner's skills from the `skills` folder of `skills.owner_plugin_dir`: `Skills` (the `## My skills` menu for both selves, `admit` for the names `start_task` carries, `section` for a worker's skill text, `plugins` for the plugin root every session loads), `SkillSource` (one read-only skills folder), `Skill` (name, description, text, folder), `lenient_front_matter` (`SKILL.md` front matter as Claude Code reads it) and `prompt_value` (`quoted` and `clip` for every text a model prompt holds) |

Configuration and prompts live outside `src/`: `config/jarvis.yaml` (every default),
`config/local.yaml` (the owner's override, gitignored, loaded by itself; `--config` names another
file), `config/presets/*.md` (the character presets), `config/personality/core.md` (the constitution,
written by `jarvis init` from a preset, then edited by the owner, gitignored),
`config/personality/probes.yaml` (written by `jarvis init`, gitignored), `config/lexicon.yaml` and `config/prompts/*.md` (one prompt per
role, `{owner}` and `{name}` substituted by `PromptLibrary`). `config/prompts/PARADIGM.md` holds
the paradigm every prompt follows (a common part, a mind part and a reflection part);
`PromptLibrary` places the parts named in a prompt's header before the prompt. Runtime state is
under `data/`, weights under `models/`.

## 2. A turn, end to end

The path of one spoken question, with the file that does each step.

1. **Hearing.** `audio/mic_stream.py` opens the microphone and delivers 32 ms blocks. Its input
   stream and the speaker's output stream are the two sides of `audio/duplex_audio.py`
   (`DuplexAudio`, handles in `audio/duplex_handle.py`), run by the audio helper
   (`audio/audio_helper.py` on `helpers/`; `helpers/sample_ring.py` holds the shared-memory rings
   between the two processes): one 24 kHz `sounddevice` duplex stream on `audio/duplex_child.py`.
   The main process's reader thread fills the speaker's ring from `speech/audio_player.py` up to
   0.1 s ahead of the speaker; the helper's callback plays that ring, resamples the played block
   and the microphone block to 16 kHz, removes Jarvis's voice against the exact block played in
   that callback with `audio/echo_canceller.py` (WebRTC AEC3, on with `audio.echo_cancel`) in
   10 ms frames, and returns frame records that the reader thread hands to `MicStream` as blocks
   with wall-clock stamps from the callback's ADC time (`audio/stamped_time.py`). Devices that
   refuse a shared stream get separate streams in the same helper: `audio/two_stream_child.py`
   writes each played block to `audio/playback_reference.py` at its `outputBufferDacTime` and
   reads it at each microphone frame's `inputBufferAdcTime`, into the same frame records.
   `audio/speech_input.py` drops blocks while Jarvis plays with `audio.echo_cancel` off
   (half-duplex, D-009), sends them to the name search with `audio.echo_cancel` on, scores each
   block with Silero (`vad_model.py`, `vad_hysteresis.py`), opens an utterance with pre-roll
   (`utterance_buffer.py`) and streams 0.5 s chunks to Parakeet on the `stt` thread
   (`streaming_transcriber.py`). It publishes `VadFrame`, `SpeechStarted`, `SpeechStopped`, raw
   `PartialTranscript`s and, at each VAD stop edge, `SpeechSegment` (the segment's 16 kHz samples
   from `utterance_buffer.py`).
   `people/speaker_labeller.py` labels each complete sentence of an utterance (a word ending in
   `.`, `?` or `!`) from the sentence's own audio across the pauses inside it: it embeds the audio
   (`people/speaker_embedder.py`, CAM++), scores it against `people/voice_gallery.py`, places it on a
   track (`people/track_assigner.py`) and publishes `SpeakerLabelled` with the person or `Guest N`
   and the identity band. Words outside a labelled sentence, and a short sentence that matches
   nobody, are unknown: they carry no label and `turns/speaker_runs.py` gives their words to the
   nearest labelled sentence.
2. **Following the speakers.** `turns/turn_controller.py` subscribes to these events and hands them to
   `turns/utterance_tracker.py`. After `turns.start_silence_s` of silence the state is
   `user_paused`: the tracker reads `SpeechInput.transcript()` (the sentences fixed so far plus
   the remainder) and calls `Responder.listen` with the speaker runs of the words said since the
   previous piece (`SpeakerRuns.piece`). The turn commits once a speech sentence waits in the
   reply; a reply of `<|nothing|>` or a tool call holds the utterance open in `user_thinking`, a
   tool call of the reply writes the words so far as an act turn (`CommitSequence.act`), and a
   resume leaves the generation running.
3. **Commit.** `turns/commit_sequence.py` `CommitSequence.commit` enters `answer_speaking` and runs
   `voice()` as the current reply (`reply_runner.py`). `voice()` closes the utterance on the
   whole transcript (`SpeechInput.close`) and runs `Responder.mind()`, which releases the
   listening reply that carries the turn's utterance, and otherwise assembles
   the turn's context (`ContextAssembler.for_turn`). On the conversation's first turn,
   `DayLines.lines` (`brain/day_lines.py`) adds the `[Last time]`, `[Today]` and `[Briefing ready]`
   lines to that context.
   The reply starts at once on the runs as they stand (`TurnRecorder.voice_preview`); the user
   turns are written after `SpeakerRuns.settled` (at most 1.5 s), and every owner check
   (`OwnerTurn`, `MemoryTools._turn`) awaits `SpeakerRuns.written` (at most 1.5 s) before it
   reads a turn or its runs.
4. **System 1.** `turns/speaker_runs.py` splits the final into `Heard` runs and
   `turns/turn_recorder.py` writes one user `TurnRecord` per run with its `person_id`;
   `brain/responder.py` `Responder.mind(turn)` streams the answer. System 1 (role `responder`,
   the model of `claude.roles.responder` (Sonnet by default, or a full model id) at `responder.effort`
   medium, `brain/responder_session.py`, thinking set by `responder.thinking` (adaptive by default),
   auto-compaction off) reads the turn as paradigm lines: `[Context]` lines of who is present and
   the identity bands, one speech line per run, `[Memory]`, `[Task]`, `[Hearing]`
   (`brain/hearing_notes.py`), `[Second thought]` and `[Background thought]`; the conversation's
   spoken record opens it. Every sentence System 1 writes is spoken as it completes. It replies
   `<|nothing|>` when the speech is meant for someone else or adds nothing.
   Past conversations enter only through recall above `brain/relevance_floor.py`; tier 1 and the
   index sit in the session prompt. `brain/exchange.py` publishes `ExchangeRecorded` with the
   reply's speech, context and `[Action]` lines when its generation ends.
5. **The voice.** `voice/voice.py` reads each `AnswerUnit` of the reply with
   `signals/reply_reader.py` and yields one `SpokenClause` per sentence, in arrival order.
6. **Speech.** `turns/spoken_reply.py` pumps the units into speech output:
   `speech/pocket_tts_engine.py` synthesises each clause on the `tts` thread and
   `speech/audio_player.py` plays it whole and publishes `PlaybackChanged` at the edges where
   samples reach the device. A steer from System 2 drops the units that wait, finishes the clause
   that plays, stops the audio at the boundary, and speaks the steered answer as the next utterance.
   With `reflection.cut_in`, a second thought that arrives while an utterance is open calls
   `ReplyRunner.cut_at_word`, which, while an utterance is open, waits for the next word boundary
   and stops the audio there; the steering line quotes the sentence and the words heard, and
   `Responder.heard_last` sets the `[Said aloud]` line to what played.
7. **Recording.** `CommitSequence._record` writes the assistant turn: the spoken words as its
   text, the latency from the last word to the first audio, the injected memory and thought ids,
   humour tags and `addressee_id`. `TurnLog` (`memory/turn_log.py`) stores it with its vector and
   read-back, and `TurnRecorded` goes out on the bus. Every turn written while `OffRecord` is on
   carries `off_record`, and a `<|nothing|>` reply writes no assistant turn.
8. **System 2.** `reflection/reflection_loop.py` starts a pass on `ExchangeRecorded`, sends the
   new room lines to `ReflectionSession` (role `reflect`, Opus at `reflection.effort` medium), and
   a `pass_thought` call stores the thought in `memory/thought_repository.py` and queues it in
   `reflection/thought_queue.py`. A second thought publishes `ThoughtPassed`; `turn_controller.py`
   cuts the speech at the next word when `reflection.cut_in` holds, steers the running reply
   (`Responder.steer` and `SpokenReply.steer`) or answers it through `turns/interjection.py` when
   nothing generates, and publishes `ThoughtResolved` with the fate. A second thought that
   arrives while the owner speaks or pauses rides with his next query through `turns/riders.py`.
   `ContextAssembler.for_turn` reads the queue through `ThoughtPort.take` for the next turn.
9. **Tasks.** When System 1 calls `start_task` (`brain/task_tools.py`), `TaskAdmission` admits
   the folder and write scope (D-117) and `workers/worker_pool.py` runs a worker
   (`task_worker.py`) at the model and effort it chose and with `started_by="quick"`. The worker
   runs in a persisted session (`workers/worker_session.py`), keeps its answer in the session and
   runs one round at a time; a message sent during a round joins it, and the round ends when every
   query sent was taken up (D-170). Every tool call becomes a `StepLine` and a `WorkerStream` event;
   a quiet session reaches System 2 through `WorkerSupervisor` (D-119), and a question the worker
   puts with `think` reaches System 1 through `WorkerQuestions` (D-172). The task's `WorkerEvent`
   becomes a `SpeechProposal` whose injection is the `[Task]` line with its speech and detail
   whole, delivered the moment the turn state is idle (`turns/interjection.py`), and System 1
   answers it; a result, notice or intention that arrives while the owner speaks or pauses rides
   with his next query as one of `Riders` (`turns/riders.py`, built in `app/mind_builder.py` and
   shared by the responder and the proposal queue), its lines first, and leaves the queue as
   delivered once that query reached the session (D-457). A speech start while an interjection
   runs, before its first audio, holds it: the controller cuts it, starts the owner's utterance,
   and `Responder.held` opens the next query with a `[Context]` line that the reply stayed
   unheard. The controller publishes `QueueNoted` for each held speech, cut reply, held item and
   commit on a held tool call. A result with `deliver="on_ask"` waits held until the owner asks
   (D-122). `started_by="reflection"`
   marks a task of System 2, whose result starts its next pass.
10. **Memory.** The responder's lines roll inside one conversation; near 500,000 tokens a background
    handover (`sdk/rolling_handover.py`, `brain/conversation_summarizer.py`) seeds a new session
    with a summary and the last 128,000 tokens (D-039); the reflection session uses the same
    handover. Ten idle minutes end the conversation
    (`turns/conversation_clock.py`), the responder rotates to a clean session, temporary guests
    are forgotten (`people/enrolment.py`), and `sleep/maintenance_runner.py` runs the sleep ingest
    (`sleep/sleep_agent.py`, with remember markers resolved by `sleep/marker_resolver.py`, person
    labels validated by `sleep/person_labels.py`, and a typed owner turn opened by
    `(typed at the keyboard)` in `memory/transcript_renderer.py`), the lessons capture and the
    character appraisal over it. The daily tier lists `sleep/core_pass.py` (the core ranking) and
    `sleep/identity_pass.py` (deletes the unnamed stored persons, the owner row stays, applies the pending corrections and fits the bands) join it through the wave-4 wiring. The
    sleep ingest, the lessons capture and the character appraisal read `TurnLog.on_record`, so
    turns written off the record stay out of their writes. Beside the conversation, `Night.run`
    waits for the night's workers and writes the briefing, `FindingShelf.lines` serves the
    findings that ride with a turn, and `OffRecord.follow` ends the off-the-record span with the
    conversation.

A reply whose stream raises is logged and recorded as failed; a turn that spoke nothing stays
silent. Every reply returns the controller to `idle`.

Barge-in: an empty Enter publishes `StopRequested`; `turns/interruption.py` cuts the reply
(`ReplyRunner.cut`: stop playback, interrupt the mind). Speech while Jarvis holds
the floor and nothing plays goes to `turns/backchannel_guard.py` first, which times it: stopped
within `turns.backchannel_ms`, it is complete after `backchannel_settle_ms`, and its words steer a
generating reply as an `owner_words` injection (the owner's `[Person]` line, written as the
owner's user turn); a wordless sound leaves the turn with Jarvis; longer speech is a barge-in.

## 3. The event bus

`bus/event_bus.py`: `publish(event)` on the loop, `publish_threadsafe(event)` and `call_soon(callback, *args)` from other threads,
`subscribe(*types, queue_size=None)` returning an async-iterable `Subscription` (bounded store,
default 256; at the bound the oldest lossy event drops and a control event is held past the
bound, each with one warning per minute). An event class sets `lossy: ClassVar[bool] = True` when it is telemetry (`VadFrame`,
`PartialTranscript`, `HumanState`, `WorkerStream`). Matching is by `isinstance`. Every event
is a frozen pydantic model in `contracts/events/`, one per file, deriving from `Event` (`ts`, and the class attribute `lossy`).

| Event | Publisher | Subscribers |
|---|---|---|
| `VadFrame`, `SpeechStarted`, `SpeechStopped`, `PartialTranscript` | `SpeechInput` | `TurnController`; the UIs for partials and VAD |
| `SpeechSegment` | `SpeechInput` (at each VAD stop edge), `MutedNameSearch` (the segment carrying a wake) | `SpeakerLabeller` |
| `SpeakerLabelled` | `SpeakerLabeller` | `JarvisTui`, `TranscriptPrinter`, `AppLifecycle` (the lexicon's roster reload) |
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
| `SessionFinished`, `SessionBridgeFault` | `SessionWatcher` | `TurnController` (a `session` proposal), `ReflectionLoop` (the finish line) |
| `ProposalResolved` | `ProposalQueue` | `MemoryStore`, `JarvisTui` |
| `QueueNoted` | `TurnController` | — |
| `TurnProvisional` (carries the end time of its last word), `TurnWithdrawn` | `UtteranceTracker` (the first at each piece, with the words after the last act turn, the second at a resume or a dropped utterance) | — |
| `MindActivity` (`generating`, `tool`) | `Responder` (each change of "a generation runs" or "a tool call runs") | the status bar |
| `ConversationStarted` | `ConversationClock` | `Heartbeat`, `JarvisTui` |
| `ConversationEnded` | `ConversationClock` | `Responder` (rotation), `Heartbeat`, `MaintenanceRunner` |
| `MaintenanceFinished` | `SleepAgent`, `LessonsConsolidator` | UIs |
| `HeartbeatTicked` | `Heartbeat` | UIs, `MaintenanceRunner` |
| `SdkRunRecorded` | `SdkSession` | `JarvisTui` |
| `ListeningChanged` | `Listening` | `JarvisTui`, `Cues` (the on and off sounds), `Transcription` (an opening ends the mode) |
| `OffRecordChanged` | `OffRecord` | `JarvisTui` (the status bar) |
| `TraceShown` | `MemoryTools` (the `trace` tool) | `JarvisTui` (the work page) |
| `VoiceBargeIn` | `SpeechInput` (speech over playback that passes the foreground gate for `audio.barge_in_ms`) | `TurnController` (takes the turn at the onset) |
| `MuteToggleRequested` | `GlobalKeys` | `JarvisTui` |
| `TranscriptionToggleRequested` | `GlobalKeys` | `Transcription` |
| `TranscriptionChanged` | `Transcription` | `Cues` |
| `ClauseStarted` | `AudioPlayer`, `TextSpeechOutput` | `BrainReducer` |
| `ReadingPaused` | `ReadingSwitch` | `BrainReducer` |
| `SpeakerCorrected` | `SpeakerCorrector` | `JarvisTui`, `TranscriptPrinter`, `LineUI` |
| `WorkerNotice` | `WorkerPool`, `WorkerQuestions` | `Cues` |
| `NameHeard` | `SpeechInput` | `Listening`; `TurnController` (a name that cuts the reply) |
| `HumanState`, `PresenceTransition`, `PresenceRollup` | `VisionService` (camera stage) | `MemoryStore`; `TurnController` for rollups |

The hot audio path uses direct awaited calls inside `turns/` (`flush`, `say`, `stop`, `respond`),
so one owner sequences everything that reaches the speaker. The bus carries perception,
lifecycle, worker results, UI input and bookkeeping.

## 4. Ports and adding a component

Ports are `typing.Protocol` classes in `contracts/ports/`, one per file, so components build and
test against each other with fakes.

| Port | Methods | Implemented by |
|---|---|---|
| `SpeechInputPort` | `load`, `open`, `set_muted`, `set_echo_listening`, `recent_audio`, `flush`, `abandon` | `SpeechInput` |
| `SpeakerEmbedderPort` | `embed` | `SpeakerEmbedder` |
| `PeoplePort` | `roster`, `introduce`, `forget_person`, `labels` | `People` |
| `SpeechOutputPort` | `say`, `stop`, `is_playing`, `speaking`, `audio_started`, `current_clause_text`, `current_clause_progress` | `SpeechOutput`, `TextSpeechOutput` |
| `FaceSourcePort` | `window`, `latest_state` | `VisionService` |
| `ResponderPort` | `listen`, `yield_floor`, `mind`, `inject`, `steer`, `heard_last`, `interrupt`, `generating`, `voice`, `connection_line`, `last_injected_ids`, `last_humour_types` | `Responder` |
| `ClauseSpeakerPort` | `speak`, `last_humour_types` | `Voice` |
| `ThoughtPort` | `take`, `take_second` | `ThoughtQueue` |
| `TaskPort` | `submit`, `running`, `all`, `cancel`, `message`, `answer`, `get`, `release`, `relaunch`, `companions` | `WorkerPool` |
| `ProposalPort` | `propose_speech` | `TurnController` |
| `ListeningPort` | `muted`, `request_mute`, `set_owner_muted` | `Listening` |

Adding a component touches these places, each once:

1. `src/jarvis/<package>/`, one class per file named after it in snake case, and `__init__.py`
   exporting the composing class; `tests/<package>/test_<file>.py` beside each file.
2. Data crossing a boundary: a pydantic record or event in `contracts/records/` or
   `contracts/events/`, re-exported from `contracts/__init__.py`.
3. Settings: a section model in `config/<name>_config.py` with required fields, a field on
   `JarvisConfig`, and its values in `config/jarvis.yaml`, the one source of defaults.
4. Claude calls: one-shot passes through `OneShot(gateway, role, system_prompt, cwd,
   max_budget_usd, effort)` (`sdk/one_shot.py`; `system_prompt` returns the prompt file rendered
   at each ask; `ask` parses the reply into a model, `text` returns it), which runs
   `ClaudeGateway.ask_once`; long-lived sessions through
   `ClaudeGateway.open(role, effort, job_id, ...)`. A `Role` is added to `contracts/literals.py`,
   to `claude.roles` and `budget.daily_usd` in the YAML, and its working directory to `RUN_DIRS`
   in `app/preflight.py`; every cap a config key sized at ten times or
   more the measured normal cost (D-040), added to the tables of `tests/config/test_jarvis_config.py`;
   every reply parsed through `sdk/json_reply.py` with the failure logged and skipped. Prompts go in
   `config/prompts/<name>.md` and reach the CLI through `PromptLibrary.file(name)`.
5. Writes: through a store in `memory/` that reads back what it wrote (`memory/read_back.py`), a
   new write location in `Preflight.write_locations`, and a maintenance pass as a job in
   `MaintenanceJobs` that does its Claude calls first and commits through `MemoryStore.pass_scope`.
6. Wiring: in the one builder of its concern under `app/` (`CoreBuilder`, `WorkerBuilder`,
   `MindBuilder`, `VoiceBuilder`, `MaintenanceBuilder`), the component set on `AppParts`, with a
   load step registered under the system's name
   (`Startup.register(system, step, close)`, or `register_open` for a step that waits for the mind
   and the voice) and a close step registered with `Shutdown.register`; the registration publishes
   the system's `SystemStatusChanged` phases, which the UI lists. A step that fails is wrapped by
   `attempt` (`sleep/maintenance_jobs.py`, beside `MaintenanceJobs.drain_end`). A helper process
   (a child that Jarvis starts, feeds one spec and hears events from) is a module whose `main`
   builds a `HelperChannel`, reads the spec, writes `ready` and then events, and ends at
   `wait_closed`; the owner builds `Helper(name, module, spec, log_path, on_ready, on_failed, ...)`
   and calls `Helper.start` and `Helper.close`, with `Startup.fail` as the `on_failed` report. The
   module imports only what its own work needs, and its package `__init__.py` exports its class
   lazily, so the child loads only those imports; its lifecycle tests start a stand-in module
   (`tests/fakes/stand_in_helper.py`).
7. The UI learns of it through bus events only.
8. Prompts: a prompt file opens with the header `---`, `paradigm: voice` or `paradigm: mind`,
   `---` to receive the matching part of `config/prompts/PARADIGM.md`; every rule is a positive
   statement (`tests/personality/test_prompt_phrasing.py` lists the reviewed exceptions); context
   builders write lines through `SignalRenderer`, and every model reply passes through
   `ReplyReader`.

## 5. Memory schema and ownership

One SQLite file, `data/jarvis.db` (WAL, sqlite-vec, FTS5), schema version 17 in
`memory/schema.sql`, which holds the `places` and `intentions` tables and the brief, session,
round, evidence and held columns of `worker_tasks` (D-116), the version-9 additions of plan F (D-169: `turns.off_record`, the night intentions, `briefings` and `waiting_findings`), the version-10 `worker_tasks.model` column and the version-11 `curiosity` kind and trigger of `intentions` (D-248), the version-12 `worker_tasks.owner_started` column, the version-13 `worker_tasks.screen` column, the version-14 `worker_tasks.worker_type` column and the `task_messages` table with its `sender` column (D-369), the version-15 `worker_tasks.persistent` column and the `waiting` status (D-440), the version-16 retry columns of the ingest and capture passes on `conversations` and the version-17 `worker_tasks.skills` column, migrated by `memory/migrator.py` with
a verified snapshot (D-027). Every call
runs on the `db` thread through `Database.run(fn)`; `Database.transaction()` and
`MemoryStore.pass_scope(...)` make a pass one transaction.

| Tables | Written by | Notes |
|---|---|---|
| `memories`, `memory_vec`, `memory_fts` | `MemoryRepository.apply` only (`rank_core` writes `core_rank`) | `speaker_id`, `subject_id`, `visibility` and `core_rank` on every memory; kinds by author: `lessons` writes `preference` and `lesson`; `responder` adds `note` markers only; `sleep_agent` writes every other kind (episode, fact, stance, reflection, procedure, anticipation, sleep_log, gist). D-003, D-023, D-025 |
| `persons`, `person_names` | `PersonStore` | the owner is person `owner`; a named person is stored; `People`, `Enrolment`, `IdentityPass` |
| `voice_profiles` | `VoiceProfileStore` | one stored voice per person: centroid and gallery embeddings as JSON; `VoiceGallery` |
| `speaker_corrections` | `SpeakerCorrectionStore` | one correction per segment, with its embedding; recorded by `SpeakerCorrector`, applied by `IdentityPass` |
| `turns`, `turn_vec`, `turn_fts`, `lexicon_events`, `humour_attempts` | `TurnLog.append` (`correct_persons` moves a user turn's person) | through `TurnRecorder`; `turns.person_id` names the speaker of a user turn, `turns.addressee_id` the person an assistant turn answers, and `turns.off_record` marks a turn spoken off the record |
| `pauses` | `PauseLog` | through `PauseRecorder` |
| `conversations` | `ConversationStore` | `ingested_ts` and `captured_ts` stamped inside `pass_scope`; `pending_ingest` and `pending_capture` are the one pending queue |
| `worker_tasks` | `TaskStore` | `WorkerPool`: each task's brief (`said`, `done_when`, `cwd`, `writes`), `round`, `session_id`, `evidence` with its note and misses, `places`, `held`, `started_by` (`quick` or `reflection`), `model`, `screen`, `worker_type`, `skills` (the JSON list of the owner's skills chosen for the task) and `persistent`, the last with status `waiting` between a companion's rounds; `kind` holds `answer` for every new task, and a stored task keeps its kind on an upsert (D-279) |
| `task_messages` | `TaskMessageLog` | every message a background task received after its brief, in arrival order, each with its sender (`owner` or `quick`), written by `WorkerPool.message` (D-369) |
| `intentions` | `IntentionStore` | what Jarvis holds to do later: kind `say`, `check`, `night` or `curiosity`, trigger `clock`, `cue`, `both`, `night` or `curiosity`, and `task_id` on a night question |
| `briefings` | `BriefingStore` | one morning briefing per local day, with its offered and read stamps |
| `waiting_findings` | `FindingStore` | a heartbeat finding or background thought with its vector, expiry and surfaced mark |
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
(ARCHITECTURE 3.13.1). Automatic recall returns memories; the turns of past conversations arrive
through `recall_deep`. Recall excludes gists, which have their own slot; every recalled item
carries the cosine its search produced, and the relevance floor keeps out past items below
cosine 0.68. Recall leaves out a memory marked `attrs.forgotten` on every path, `recall_deep`
included, and `recall_deep` leaves out off-record turns and the source turns of forgotten
memories; `Retriever.about` reads a person's memories behind the privacy gate. Every memory
carries `attrs.source`; `Retriever` multiplies `kind_weight` by the
`memory.source_weight` of that source, and `recall_deep` applies no source factor. A memory whose
source is in `memory.injection_scan.untrusted_sources` and whose text matches a configured
pattern is stored with `attrs.flagged` and a WARNING; recall and `SelfModel` leave out a flagged
memory and a stance whose evidence names one (D-056, D-057). A memory with `visibility =
'private'` joins `Retriever`'s automatic recall when its subject is present with identity band
`known` or the turn names its subject (`PersonStore.names`); `recall_deep` searches every memory
that heads its `supersedes_id` chain and the turns of past conversations, and every hit passes
the same gate: a private memory or another person's turn joins when the person is present at band
`known` or named in the request's words (D-073, D-102). Memory reaches the mind in four tiers
(D-074): the core (`CorePass` ranks rules, pinned memories, open threads and the facts at
`memory.core_min_retrievability`, within `memory.core_budget_tokens`) and the index
(`MemoryIndex`, within `INDEX_GUARD_CHARS`) in the session prompt, the matches of each turn as
`[Memory]`, and the archive through `recall_deep`; `DailyPass` archives an episode or fact below
`memory.archive_below_retrievability` once it holds no pin and sits outside the core (D-134).

## 6. Claude sessions

Invariants (CLAUDE.md, `sdk/client_factory.py`): every session opens through `ClientFactory` with
`strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `setting_sources=[]`,
`CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`, `CLAUDE_CODE_DISABLE_ATTACHMENTS=1`,
`permission_mode="dontAsk"`, the four mutating built-ins disallowed, absolute paths for the system
prompt and working directory (a relative one raises), and `FolderPolicyHook` on the file tools when
the options name read roots. The flag `--no-session-persistence` rides on each one-shot session; a
worker session opens with `persist=True` and its `session_id`, and reopens with
`resume=<session_id>`. With `skills.owner_plugin_dir` set, every worker session also loads the
owner's plugin at that root through `plugins` and holds the `Skill` tool in `tools` and
`allowed_tools` in both permission modes; the owner fills the root (`plugins/` in the repository,
gitignored) with the `skills` symlink and any other plugin parts, and `setting_sources`, the permission mode and the deny rules stay as they are. A
session with the loop guard carries `RepeatBreakerHook`, which denies the third identical tool
call. The worker's settings file from `WorkerPolicy` holds the deny rules, the
`Bash(osascript:*)` and `Bash(shortcuts:*)` rules, and the sandbox key. With `claude.permissions: auto` (a local config; the shipped default
is `safe`) the `worker` role opens with `permission_mode="auto"`; a writing worker adds the
mutating tools, a read-only worker keeps the four built-ins disallowed, and the web tools stay in
`tools` so each call reaches the permission classifier. `setting_sources=["project"]` and the
folder's CLAUDE.md files load in a trusted folder, and `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` keeps
them out of every other session. Every other role keeps the `safe` options, and
`strict_mcp_config`, `ENABLE_CLAUDEAI_MCP_SERVERS=false` and `FolderPolicyHook` hold in both modes
(D-075, D-111). Each `SdkSession` meters its runs into `sdk_runs` and publishes
`SdkRunRecorded`; `BudgetLedger` refuses a role past its daily cap and totals the day's spend
across every role on the configured `time.timezone` day. The UI shows no spend. Effort is fixed
per client.

| Role | Model | Effort | Used by | Session cap key |
|---|---|---|---|---|
| `responder` | Sonnet (any alias or full model id) | `responder.effort` medium, `responder.thinking` adaptive or disabled, auto-compaction off | `ResponderSession` (System 1, mind and voice) | none |
| `reflect` | Opus | medium, adaptive thinking, auto-compaction off, read tools over the root folder | `ReflectionSession` (System 2) | none |
| `worker` | the task's model; Opus from `claude.roles.worker` as the default; a companion's `opus` start runs on `workers.persistent_model` | low, medium or high per task; auto-compaction off for a companion | `TaskWorker` through `WorkerSession` (a persisted session, rounds, steps; a companion session rolls through `RollingHandover`) | `workers.max_budget_usd.<effort>`, and `workers.persistent_budget_usd` for a companion |
| `escalation` | Opus | high by default | `EscalationRunner` | `workers.escalation_budget_usd` |
| `sleep_agent` | Sonnet | medium; low for gist rewrites and the handover summary | `SleepAgent`, `DailyPass`, `GistLongPass`, `ConversationSummarizer` | `sleep.*_budget_usd`, `responder.summary_budget_usd` |
| `sleep_light` | Sonnet | low | `GistLightPass`, `LexiconCurator` | `sleep.gist_budget_usd`, `lexicon.curate_budget_usd` |
| `lessons` | Sonnet | low for `CapturePass`; medium for the nightly and weekly passes | `CapturePass`, `LessonsNightlyPass`, `LessonsWeeklyPass` | `lessons.capture_budget_usd`, `lessons.nightly_budget_usd`, `lessons.weekly_budget_usd` |
| `heartbeat` | Sonnet | low | `WikiReadTick` | `heartbeat.max_budget_usd` |
| `verifier` | Haiku | low | `SentenceCheck`, the plays-along label of `AppraisePass` | `sleep.check_budget_usd`, `character.verify_budget_usd`, `character.appraise_budget_usd` |
| `personality` | Sonnet | low (appraise, duel, judge), medium (character pass, portrait) | `character/` passes | `character.*_budget_usd` |
| `probe` | Haiku | low | `ProbeSuite` answers | `character.probe_answer_budget_usd` |

Models come from `claude.roles`; daily caps from `budget.daily_usd`. Caps are runaway guards:
`RepeatBreakerHook` ends a run of identical calls, and each worker session carries the dollar
guard of its effort (D-040, D-110). Tests replace the gateway with
`tests/fakes/fake_gateway.py`.

## 7. Configuration and its readers

`JarvisConfig.load(defaults, override)` reads `config/jarvis.yaml` and merges the override file
key by key; the CLI passes the `--config` file when given, else `config/local.yaml` when it exists.
Paths resolve to absolute paths against the working directory. The app passes each section to the
classes that read it:

| Section | Read by |
|---|---|
| `paths` | `cli.py`, the builders of `app/` and `AppLifecycle`, `Preflight`, `ModelFetcher`, `MemoryStore`, `ContextAssembler`, `BodyFacts`, `Brain`, `TaskAdmission` (the root folder), `FileSearch` (the root), `WikiList`, `DocumentPicker`, `Lexicon`, the character, lessons and sleep passes for their run directories |
| `access` | `WorkerPolicy` (`deny_read`), `FileSearch` and `DocumentPicker` (`deny_read`), `CoreBuilder` (the file search's deny list), every session's `FolderPolicyHook` and settings file |
| `owner` | OWNER NAME (placeholder, written when the owner-name package lands): the readers of the owner's name and the config key |
| `people` | `Enrolment` (`owner_enrol_s`), `VoiceGallery` and `SpeakerBands` (`t_hi`, `t_lo`, `tie_margin`, and the per-person thresholds `IdentityPass` fits) |
| `claude` | `ClientFactory` (roles, `config_dir`, `permissions`), `TaskAdmission` (`permissions`), `Preflight`, `BodyFacts`, model names stored by passes |
| `audio` | `SpeechInput`, `HalfDuplex`, `HearingNotes` (`unsure_confidence`), `BodyFacts` |
| `listen` | `Listening`, `NameGate`, `SpeechInput` and `MutedNameSearch` (the wake path and the muted window) |
| `tts` | `SpeechOutput` (`engine`, `voice`, `pocket_volume_db`, `qwen_volume_db`, the output stream, and the Qwen model that `qwen_size` selects, `voices_dir`, `qwen_voice` and the streaming interval through `QwenTtsEngine`), `TextSpeechOutput`, `ModelFetcher`, `BodyFacts` |
| `vision` | `JarvisApp` (always off from the CLI), `VisionService`, `GazeClassifier`, `BodyFacts` |
| `turns` | `TurnController` and its parts (`UtteranceTracker` with `start_silence_s` and `silent_close_s`, `PauseRecorder`, `BackchannelGuard`, `ConversationClock`), `FusionRule`, `LoopWatch` (`turns.loop_stall_s`) |
| `responder` | `ResponderSession` (effort, `read_files`), `Responder` (handover thresholds, warm-up, connection line), `ContextAssembler` (budgets), `BodyFacts` (effort), `Brain` (summary cap) |
| `reflection` | `ReflectionSession` (effort, handover thresholds), `Calibration` (`bar_window`, `max_cases`), `ReflectionPrompt`, `TurnController` (`cut_in`), `VoiceBuilder` (`cut_in`) |
| `workers` | `WorkerPool` (`persistent_model`), `TaskWorker` (`allow_web`, `persistent_idle_s`, `persistent_budget_usd`, the rolling quartet `carry_verbatim`, `handover_at`, `force_at` and `context_window`), `WorkerPolicy` (`trusted_folders`), `WorkerSession` (`idle_close_s`), `WorkerSupervisor` (`quiet_s`), `TaskAdmission` (`trusted_folders`), `WorkerBuilder` (escalation cap; `owner_plugin_dir` builds `OwnerSkills` and is the plugin every `TaskWorker` session loads) |
| `automation` | `Mac` (the switches, timeouts, `mail_model`, `mail_guard`), `ChromeOpener` (`chrome_bundle`, `chrome_ready_s`, `poll_s`), `EventStore` (`eventkit_timeout_s`), `ApprovalGate` (`approval_s`) |
| `show` | `Show` (`aspect`, `area`, `start_s`, `ack_s`, `max_bytes`, `artifact_chars`, `artifact_files`, `artifact_bytes`), `WorkerBuilder` |
| `memory` | `Retriever`, `MemoryRepository` (`initial_stability_days`, `stability_guard_days`), `MemoryStore`, `UsePass`, the gist passes, `DailyPass` (`archive_below_retrievability`), `CorePass` (`core_budget_tokens`, `core_min_retrievability`), `ContextAssembler` (recall sizes, `recall_guard_items`, relevance floor), `BodyFacts` |
| `sleep` | `MaintenanceRunner`, `SleepAgent`, `DailyPass`, `MaintenanceBuilder` (gist and check caps) |
| `lexicon` | `Lexicon`, `LexiconMatcher`, `AliasGuard`, `LexiconCurator`, `ContextAssembler` (terms line) |
| `character` | `Character` and its passes, `CharacterBlock`, `Personality`, `ContextAssembler`, `MaintenanceBuilder` (weekly time, heartbeat weights), `MindBuilder` (the interest half-life of a waiting finding) |
| `findings` | `MindBuilder` (`min_cosine`), `FindingShelf` |
| `lessons` | `LessonsConsolidator`, `CapturePass`, `LessonsNightlyPass`, `LessonsWeeklyPass`, `RuleWriter`, `ObservationGroups`, `PromotionPolicy`, `SelfModel` |
| `skills` | `Skills` (`menu_max`, `owner_plugin_dir`), `WorkerBuilder` |
| `heartbeat` | `Heartbeat` (`parallel`, and the budget and schedule keys), `AdmissionPolicy`, `WikiReadTick` (`recent_days`, `max_turns`, `find_files_top`, `max_budget_usd`), `WikiTopics`, `WikiList`, `FileSearch` (`find_files_top`, `list_folder_top`, `recent_days`), `Curiosity` (`steer_share`), `Steers` (`steer_half_life_days`, `steer_dry_reads`), `ProposalGate`, `ProposalQueue`, `TurnController` |
| `logging` | `cli.py` (the file sink's level), `CoreBuilder` (`tool_result_chars`, passed to `ClaudeGateway`) |
| `budget` | `ClaudeGateway` through `BudgetLedger` |
| `usage` | `ClaudeGateway` (`probe`), `UsageGate` (the probe cadence and the two refusal lines) |
| `ui` | `TerminalUI`, `JarvisTui`, `StatusBar`, `LineUI` |
| `time` | `Personality` (`TimeSense`), `MemoryStore`, `SleepAgent`, `DailyPass`, `Accumulator`, `PortraitPass` |

## 8. Tests

- `tests/` mirrors `src/jarvis/`: `tests/<package>/test_<file>.py` tests
  `src/jarvis/<package>/<file>.py`. Test names are sentences of behaviour
  (`test_where_i_live_carries_the_folder_from_config`).
- `pytest-asyncio` runs in auto mode; async tests and fixtures need no decorator. A real wait in
  a test becomes a condition (`until`), a drain of the event loop (`drain`) or an advance of the
  virtual clock.
- Fakes: `tests/fakes/` holds `FakeClaudeGateway` (scripted sessions per role, records every
  `open`), `FakeSdkSession` (replays one message list per `ask`, honours `interrupt`),
  `FakeRunSink` and `FakeEmbedder`. Each package keeps its own `conftest.py`, `fakes.py` and
  `samples.py` (`tests/brain/fakes.py`, `tests/turns/fakes.py`, `tests/contracts/samples.py`, ...).
  Tests use synthetic audio and images only. `drain()` in `tests/turns/fakes.py` yields to the
  loop until no callback is ready, at most 200 times, and runs one `settle()` when the default
  executor holds work; import it as `from tests.turns.fakes import drain`. An absence check
  drains the loop first and then reads `subscription._queue.empty()` on the subscription that
  `aiter(bus.subscribe(...))` wraps.
- Markers (`pyproject.toml`): `models` needs downloaded weights (Parakeet, VAD, Smart Turn,
  Pocket TTS, the embedder, the CAM++ speaker model in `tests/people/test_speaker_embedder.py`),
  `sdk` makes a live Claude call (the `test_live_*.py` files, among them
  `tests/turns/test_live_speaker_runs.py`), `perf` is sensitive to machine load (the brain
  view's loop-delay test). `uv run pytest -q` deselects `models`, `sdk` and `perf`; `-m sdk`,
  `-m models` and `-m perf` run them.
- The suite runs on two `pytest-xdist` workers (`-n 2` in `addopts`): three runs of 3257 tests
  took 33.65 s, 33.50 s and 33.90 s, against 54.33 s in one process (D-231). A targeted run adds
  `-n 0` and runs in one process. Every test has a 60 s limit from `pytest-timeout` 2.4.0 (`timeout`
  in `pyproject.toml`); tests marked `models`, `sdk` or `perf` have 600 s (D-233).
- `tests/personality/test_prompt_phrasing.py` scans every file of `config/prompts/` for negated
  rule phrasing and lists each reviewed exception; a new negation fails it.
- `tests/memory/round_2_schema.sql` is the round-2 schema the migration tests start from. The
  version-1 and version-2 sample databases and the migrated template are built once per session
  (`version_1_database` and `version_2_database` in `tests/memory/conftest.py`, `migrated_database`
  in `tests/conftest.py`), and each test copies its template. Test copies open with
  `PRAGMA journal_mode = MEMORY` (`tests/db_template.py`), and
  `tests/memory/test_database.py::test_open_sets_wal_foreign_keys_and_sqlite_vec` opens its own
  database with the production pragmas.
- Configuration tests load the real `config/jarvis.yaml`; `tests/config/test_jarvis_config.py`
  holds the measured basis of every cap.
- The done gate is `uv run ruff check src tests` clean and `uv run pytest -q` green.

### Voice harness

`tools/voice_harness.py` runs the real app in voice mode with real models and live Claude, the
microphone replaced by recorded audio and the speakers by a silent sink. `JarvisApp` takes
`input_stream` and `output_stream` factories and hands them to `SpeechInput` (through `MicStream`)
and `SpeechOutput` (through `AudioPlayer`); at `None`, the default, the audio helper serves both
through `DuplexAudio`. The harness gives both, so its run opens no device. `tools/file_mic.py` (`FileMic`) delivers a waveform as
512-sample blocks in real time and then silence; `tools/silent_sink.py` (`SilentSink`) consumes
output blocks at playback speed; `tools/clip_script.py` (`ClipScript`) joins audio files and
silences into the waveform. `tools/timeline_recorder.py` notes bus events, clause starts and
playback edges; `tools/timeline_report.py` merges them with the log lines and the stored turns
into one table.

```
cp data/jarvis.db <scratch>/data/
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
System 1 is one model as mind and voice, speaking every sentence it writes; System 2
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
to the daily list of `app/maintenance_builder.py`. The last section of `research/PROGRESS.md`, "Where we
left off", states the current step (the owner's hands-on test, a local commit on his yes) and the known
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

## Developer tools

`tools/` holds developer tools, run from the repository root as `uv run python -m tools.<name>`.
`tools/echo_check/` is the echo measurement (`EchoCheck`), run once by the owner to set the
canceller's shipped defaults: `uv run python -m tools.echo_check` plays one sentence with Jarvis
stopped while the owner stays quiet, and once more while he says "Jarvis, what time is it" over
it, through the plain microphone, after a quiet room and his voice alone. The recordings, a copy
of the voice profile database and `report.md` land in `data/echo_check/<YYYYMMDD-HHMMSS>/`; the
report holds the echo level that remains after each echo canceller and whether "Jarvis" is heard
over playback with its owner score. `--analyse DIR` analyses a recorded folder again. The tool
needs the microphone and speaker permission of the Terminal and the group installed by
`uv sync --group echo`. Its classes: `DuplexRecorder` (one duplex `sounddevice` stream that plays
a signal and records the microphone with the played samples and the hardware lag), `CueTimeline` (cues at
set times of a recording), `EchoCanceller` (WebRTC AEC3 through the `pywebrtc-audio` or `livekit`
wheel), `EchoMetrics` (level, ERLE, room floor), `EchoSession` (`session.json` and the WAV
names) and `EchoAnalysis` (the report: echo residuals, Parakeet transcripts, `NameGate` and owner
cosine).
