# Jarvis codebase

This file is the map for a Claude session that continues Jarvis from the repository alone. It
names where things live, how a turn moves through the code, the contracts between components and
the conventions the code follows. `CLAUDE.md` holds the rules of the project and how it is
developed; `docs/ARCHITECTURE.md` holds every contract in detail; `docs/DECISIONS.md` holds the
choices by id (D-001 to D-479); `.claude/memory/` states where work stands. The lean
Jarvis is the cut of D-477; the full design lives at the tag `full-jarvis-2026-11-26`.

Read in this order: `CLAUDE.md`, `.claude/memory/MEMORY.md` and its files, the last section of
`.claude/memory/MEMORY.md`, this file, then the ARCHITECTURE section of the package you touch.

## 1. Package map

Source lives in `src/jarvis/<package>/`, one class per file, and each package's `__init__.py`
exports the one class that composes the rest.

| Package | Exports | Role |
|---|---|---|
| `app/` | `JarvisApp` | builds and wires every component: `JarvisApp.run` calls the builders in order on one `AppParts` (the components of one run, set in build order; the wiring lambdas read them at call time): `CoreBuilder` (the bus, memory, the owner's name, the time sense, the prompt library, startup and shutdown, then round one and the gateway, the lexicon and the speaker runs), `ToolsBuilder` (the send gate, the Mac part over one `ReadCheck`, the owner's skills), `MindBuilder` (the intentions, the reload and shutdown triggers, the sessions bridge, listening and transcription, the riders and the brain with every System 1 tool), `VoiceBuilder` (speech in and out, the terminal UI, then round two and the turn controller), and `AppLifecycle` owns start, wait, reload and close (`RELOAD_CODE`, re-exported by `jarvis_app.py`); `Startup` (registered load steps, readiness per system, input opens on mind and voice `ready`), `Shutdown` (registered close steps in reverse order), `StatusPublisher`, `status_proposal` (a `[Status]` speech proposal), `Preflight` (startup guard and the write list), `ModelFetcher` (pinned Hugging Face revisions and SHA-256 checks on direct downloads; `required`, `present` and `listing` serve `init` and `fetch-models --list`), `Initializer` (`jarvis init`, the first-install and upgrade path, safe to run again: `ClaudeMdSection` appends the `## Messages from Jarvis` section to a `CLAUDE.md` once; `DataFolder` creates the folders and names the pending steps a normal start reports; then the checks of `ModelFetcher.required/present`, the bundled plugin and `MacPermissions`); the Ctrl+R reload: `ReloadState`, `ReloadStore` (`data/run/reload.json`, written atomically, taken once), `ReloadPreflight` (`uv sync` when `pyproject.toml` changed, then `import jarvis.cli` in an isolated interpreter), `ReloadWatch`, `ReloadTrigger`, `SelfTools` (the `reload` tool), `LoopWatch` (a daemon thread that appends every thread's stack to `data/logs/stalls.log` when the event loop stands still past `turns.loop_stall_s`), `LogSetup` (at start the raw logs over `logging.file_mb` get a date stamp and `LogRetention` sweeps `data/logs/`; `jarvis.log` gets an INFO sink and `debug.log` a DEBUG sink when `logging.debug` is on, both rotated by `LogRotation`; the run's first line is `Jarvis starting: run=R-…`) and `HealthBeat` (the `Health:` INFO line every `logging.heartbeat_min` minutes, from a loop task) |
| `agents/` | `Agents` | Jarvis's own agents, research helpers (D-505, D-507): `Agent` (one Claude Code session, opened with replay, on one task: `start`, `message`, `interrupt`, `stop`, `resume`, `close`, the entries, the owed echoes of messages sent mid-turn, the status `starting`, `running`, `idle` (the query ended and the process closed), `stopped`, `failed`), `AgentOpener` (opens the session as role `agent` with `SESSION_TOOLS`, the Mac tools named in `JARVIS_TOOLS`, `escalate` and the `ToolFence` hook), `AgentPrompt` (`agent.md`, the sections of `StandingSections`, the skills listing and the brief), `AgentHistory` (the sender tag of a message and the entries rebuilt from the session jsonl), `AgentStore` (`data/agents/agents.json`), `EscalateTool`, `AgentTools` (System 1's eight `agent_*` tools), `AgentFolders` (the run folder `data/run/agents` every new agent works in and the legacy folder `paths.wiki_dir` of earlier sessions), `ProcessRss`; `Agents` holds the agents, the cap `agents.max_running` (16, a runaway guard and the number of cores), the cores (`AgentRecord.core`: the lowest free one from the start, kept while the agent runs and for `agents.keep_s` seconds after it finishes, then None and the agent is recent; with every core held a start moves the finished agent idle longest to recent; a message gives a recent agent a core; the brain view's GPU lights the tile of each running agent's core through `BrainState.cores`), the futures of blocking questions and the owner-facing API (`snapshot` lists every agent not deleted, newest first; `record`, `entries`, `message` (wakes an agent that is not live on a core, or keeps the message with `record.waiting` set until a core frees), `interrupt`, `stop`, `delete`, `answer`; an agent is named by `Core N`, its name or its id) |
| `audio/` | `SpeechInput` | `load` (Parakeet, VAD) and `open` (microphone); utterances, `SpeechSegment` at each VAD stop edge, Parakeet partials and finals (a partial carries the end of the audio it covers), the lexicon matcher on finals and the tail correction over `AudioConfig.partial_tail_words` words, the muted wake (`NameGate`, `MutedNameSearch`, `Listening`; `TextListening`, the open gate of text mode that records mute requests, serves `mute` under `ui.typed_as_spoken`; `AddressClassifier` judges whether the words around the name speak to the assistant, the name replaced by `[NAME]`: a logistic head over the EmbeddingGemma embedding (`mlx-community/embeddinggemma-300m-bf16` on MLX) of up to 12 words before and 8 after the name joined with six punctuation indicators, its weights `audio/address_classifier.npz` in the repository, trained by `tools/train_address_classifier.py`; `NameGate` asks it for every muted name and for every typed line during a reply; `Transcription`, the mode that records from the owner's `transcribe` key to its next press: `SpeechInput.start_dictation` sends every block to a `Dictation`, which streams it to Parakeet, commits the sentences that read the same in `STABLE_PARTIALS` partials and drops their audio, cuts at the quietest stretch with one batch pass when the held audio nears the stream's timed span, and `finish_dictation` runs one batch pass over the rest; the whole text goes on the clipboard and in with one Command-V through `TextTyper.paste`, and the `TranscriptionBadge` of `badge/` shows the recording, while Jarvis stays muted), echo cancellation and the voice interrupt (while playback is guarded by echo cancellation the cleaned blocks take the ordinary path; speech that passes `ForegroundGate` for `audio.barge_in_ms` publishes `VoiceBargeIn`, with the VAD state cleared at each span start; `DuplexAudio` runs speaker and microphone in the audio helper (`Helper` on `jarvis.audio.audio_helper`, its stderr as DEBUG lines in `debug.log`: one duplex stream whose callback work `DuplexChild` does, with the playback, the resamplers, the canceller and the timing checks, or, on devices that refuse a shared stream, an output and an input stream whose callbacks `TwoStreamChild` runs, aligned through `PlaybackReference` by PortAudio's timestamps; `StreamGuard` reports a stream that ends early; four `SampleRing`s in shared memory carry the played samples and the float32 cue samples mixed into each of them (`AudioPlayer`'s callback reports them through `time_info.cue`, zeros for a block without a cue) to the helper and the 10 ms frame records and the timing anomalies back, and the helper's reader thread in the main process wakes on the helper's wake byte, feeds `EchoSpans`, delivers the microphone blocks and runs the player's callback until the play ring holds `LEAD_S` (0.1 s) ahead of the speaker; a crashed helper restarts on the same rings and continues at their positions) and cleans each microphone block against the reference of the block played in the same callback (the played samples less the cue samples, so a cue-only block gives a zero reference, D-543), `EchoCanceller` runs one livekit module with AEC3 set by `audio.echo_cancel` and noise suppression by `audio.noise_suppression` (off), `EchoReset` holds the live canceller and a spare that a daemon thread builds ahead of time, marks the canceller stale at an audio slip (an input overflow or underflow, a DAC step, a late callback) and swaps the spare in at the first played block of the next reply (non-zero playback after `GAP_S` of zeros; one swap per reply, an assignment on the audio callback), and the helper reports the stream's input and output latency and each swap through the `SWAP`, `IN_LATENCY` and `OUT_LATENCY` anomalies that `DuplexAudio` logs, `EchoSpans` groups its blocks into one span per reply (a span ends after 1.5 s of all-zero reference reads and when the stream stops) and logs one INFO line per span with the decibels removed and the dropouts, `EchoSpan` builds the line, `EchoHealth` logs a second INFO line per span from a background thread (the decibels of Jarvis's echo the canceller removed, measured on the reference-correlated part, with the lag and the echo-to-other-sound ratio, or unknown) and `EchoDump` saves each span's microphone, reference and cleaned audio under `data/echo_dumps/` when `audio.echo_dump` is on, the audio callback handing it the block lists and its thread joining and writing them), and `UtteranceDump` saves each utterance's audio and its speech edges, partials and final text under `data/utterance_dumps/` when `audio.utterance_dump` is on, `SpeechInput` handing it a copy of the utterance at flush, close and abandon); `StreamingTranscriber` logs `Partial pass done` and `Final pass done` at DEBUG, each with its audio length, queue wait (`waited_s`) and run time (`took_s`); at a VAD stop edge the stream's drain is skipped while `turn_text_only()` holds in listening, and the batch final covers the pending audio (D-556) |
| `badge/` | `TranscriptionBadge` | the floating badge of a transcription recording: `TranscriptionBadge` launches `python -m jarvis.badge.badge_helper <data>/badge.json` and writes it one JSON line per state (`recording`, `finishing`, `pasted`, `hidden`) and per level, at most 20 a second; the helper (`badge_helper.py`) runs a non-activating AppKit panel on every Space, drawn by `BadgeView` from the geometry of `BadgeDots`, fed by `BadgeFeed` from stdin and placed by `BadgePlace` (dragged anywhere inside a screen's visible frame, remembered in `badge.json`, bottom-right by default); it shows only while a recording runs and ends when Jarvis closes the pipe |
| `brain/` | `Brain` | System 1: `Reflector` (one Sonnet query per run that writes `MEMORY.md`, the owned skills and the threads from the turns since `memory_pass.last_ts`, closes each open thread named by a `=== close threads/open/<slug>.md` block of its reply (the one-sentence reason, led by the date, is appended to Where it stands; each message carries a `# Review today` section of the open threads' slugs, last-changed dates and Open questions), and holds each timed intention of its reply, an `intentions/<thread-slug>.md` block whose `due:` line is a local time, as an open clock intention in `IntentionStore`), `ThreadTools` (`recall_thread`, one thread whole by name), the `Responder` with its rolling handover and `ResponderSession` (the session, whose `JarvisTools.judged` lists the tools the permission classifier judges under `claude.permissions: auto`, built from the `JUDGED` of the tool sets; with `ToolSearch` when `responder.tool_search` is on and write tools in Jarvis's root under `claude.permissions: auto`), `Reply` (one generation: `listening` while it answers the pieces of an utterance, `live` once `mind` releases it), `SessionFork` (the fork of System 1's session opened at a speech onset, rewound before an unheard reply, that a superseding piece switches to), `Piece`, `batch_heard` (a batch's runs joined, a lowercase continuation dropping the full stop before it) and `count_sentences` (in `audio/sentence_count.py`), `SaidLine`, `Exchange` and its `ExchangeRecorded`, the `Sentences` splitter, the speak tool (D-558, D-570: `SpeakTools` (`speak`, one paragraph per call), `SpeakStream` (decodes a call's `text` as its JSON input streams in), `SpeakCall` (a call's ledger line with the sentences of its text), `SpeechLedger` and `SpeechLine` (the ids `S<n>` and statuses `queued`, `played`, `dropped` of the session's lines; `speak_ids()` maps each call to its id), `Responder.stop` with `ResponderSession.kept_point` (the one stop of a committed reply and its rewind point)), context assembly in paradigm lines (`ContextAssembler`, which writes the tool package's app lines (`Brain`'s `tool_summary`) where `responder.md` holds `{tool_summary}`; `SessionPrompt`, `TurnContext`), `CoreLayers` (the enclave every session shares), body facts, `HearingNotes`, `ConversationSummarizer`, `ExchangeSummarizer` (one background Haiku query per exchange with tool calls, through `ExchangeLog`), `ResponderSession` logging `Responder first event`, `Responder first thinking`, `Responder first token`, `Sentence released` and `Speech text` (each speak line's text with its id) per query at DEBUG, and `JarvisTools` (the `jarvis` MCP server: `mute` beside the Mac, screen, transcription, reload, intention and Claude Code session tools), `RecordTools` (`off_record`: the turn log's off-the-record span on the conversation) `LexiconTools` (`lexicon_correct`: `Lexicon.correct_now`) and `OwnerTools` (`owner_name`: `OwnerName.learn`) |
| `voice/` | `Voice` | one `ReplyReader` over System 1's `AnswerUnit`s: one `SpokenClause` per sentence, the humour tags of the spoken clauses, and the time to the first clause |
| `bus/` | `EventBus` | in-process typed events with bounded subscriptions: at the bound a `Subscription` drops its oldest lossy event (telemetry: `VadFrame`, `PartialTranscript`) and holds every control event |
| `cli.py` | `main` | the `jarvis` command and its subcommands |
| `config/` | `JarvisConfig` | one pydantic model per section of `config/jarvis.yaml` (`LoggingConfig` sets `debug`, `keep_days`, `max_total_mb`, `file_mb` and `heartbeat_min`) |
| `contracts/` | records, events, ports, literals | the data and interfaces shared across components |
| `helpers/` | `Helper` | the toolkit of Jarvis's helper processes: `Helper` keeps one `python -m <module>` child alive across runs (first `start` raises `HelperError`; an unplanned exit restarts it on the reader thread; the third exit within 60 s stops it with one ERROR and `on_failed`), `HelperProcess` runs one child (spec line on stdin, ready line on stdout within `READY_S`, one reader thread for events and the optional wake pipe, `close` by closing stdin), `HelperChannel` is the child's side (spec, `ready`, `failed`, `event`, `error`, `wake`, `wait_closed`; standard library only), `SampleRing` is the shared-memory ring of a helper that streams; the hot-key helper and the audio helper use it |
| `hotkeys/` | `GlobalKeys` | `GlobalKeys` runs the hot-key helper (`Helper` on `hotkey_host`; its spec lists each key's name, Carbon modifiers and key code, parsed from `KeyCombo` in the main process; the host is `ctypes` and Carbon only, `CarbonHotKeys` registers each key through `RegisterEventHotKey`, exclusive, by virtual key code, and `run` enters `RunApplicationEventLoop`) and turns its `key` events into `StopRequested(source="hotkey")`, `MuteToggleRequested` and `TranscriptionToggleRequested`. A registration status other than `noErr` logs a WARNING naming the key; a failed or stopped helper reaches the status bar through `Startup.fail`. `TerminalUI` starts it in `run`, where the helper launches in the background, and ends it in `close`, in both UIs; `JarvisTui` runs `action_toggle_mute` on `MuteToggleRequested`. `ui/layout_keys.py` and `ui/system_layouts.py` bind the TUI's mute key to the characters of the physical M key in every enabled layout (`UCKeyTranslate`). |
| `ids.py` | `new_id` | prefixed ULIDs (`T-` turn, `M-` memory, `K-` task, ...) |
| `intentions/` | `Intentions` | what Jarvis holds to do later, by clock time: `IntentionStore` (the `intentions` table), `IntentionClock` (due clock intentions proposed as `intention` speech proposals and closed as done once delivered, a missed one stating its original time), `IntentionTools` (`hold_intention` with `text` and `at`, `list_intentions`, `drop_intention`), `Intentions.held` (one `<time> \| <text>` line per open clock intention, read into the session prompt) |
| `lexicon/` | `Lexicon` | shared terms: the matcher with its phonetic key, the seed from `config/lexicon.yaml`, the ordinary-word and vocabulary key sets (`word_sources`), `correct_now` (the owner's corrections of misheard words, stored as a term and an active alias); the wake word reads it |
| `mac/` | `Mac` | the owner's Mac apps (each tool set carries a one-line `SUMMARY`, collected by `Mac.summary()`, and a `JUDGED` set of the tools the permission classifier judges, collected by `MacTools.judged()`; each tool description is a sentence followed by `- ` bullets of operational facts): `OsaRunner` (one script, its timeout and its errors), `AppLauncher`, `FocusKeeper`, the Calendar and Reminders books through EventKit (`EventStore`, `ReminderBook`, `ReminderFlags`, `CalendarBook`), Mail through JXA (`MailApp`, `MailReader`, `MailLister` (mailboxes, message pages, threads), `MailEditor` (`is_trash`), `MailSender`), the players (`PlayerRemote`, `MusicLibrary`, `SpotifyRemote`), `ChromeOpener`, Safari through JXA (`SafariApp` (tabs named `window:tab`, page text, page JavaScript, opening into Jarvis's own window in the background, navigating, closing), `SafariPage` (find, links, click, fill, submit and scroll as fixed page functions with a JSON query), `SafariBookmarks` (`Bookmarks.plist`, open with Full Disk Access), `SafariTab`), Terminal through AppleScript `do script` (`TerminalApp`, `TerminalTools`: `terminal_run` (a new tab opened in the background, its window id read from the tab `do script` returns), `terminal_type`, `terminal_read` (the end of a window's scrollback, bounded by `automation.terminal_read_chars`), `terminal_windows`), `AppFront` and `AppFrontTools` (`show_app`: Safari raises Jarvis's own window through `SafariApp.raise_own`, Terminal the window `TerminalApp` last worked in, every other driven app activates with its front window; D-511), Safari upload (`SafariPage.upload` moves a file in base64 chunks through `do JavaScript`, assembles a `File` and assigns it to an `input[type=file]` or drops it on any other element; `safari_upload` reads the input back), the screen set (`WindowFinder` and `ScreenShot` (the screen look), `TextTyper` (the front window's app read through Quartz and checked by name, the text put in by Command-V posted as Quartz keyboard events, or typed in chunks posted to a Chromium browser's process, while that app holds the front, and the clipboard fill of `copy_text`, behind one gate), `Clipboard`, `ScreenTools` (`look_at_screen` with each look logged, `type_text`, `copy_text`, System 1's `type_text` into the app in front through `TextTyper.put_front` and its `copy_text`; `TextTyper.paste` puts a transcription on the clipboard and presses Command-V once)), the per-app tool classes (`RemindersTools`, `CalendarTools`, `MailTools`, `MusicTools`, `SpotifyTools`, `SafariTools` (a form's submit and a click on a submit control staged for the owner's yes)), and `Mac`/`MacTools` composing them (`MacTools.tools()` returns every tool of every set switched on), `Mac` taking `readable` and `writable` from one `ReadCheck`; `tool_reply` answers a tool's errors as text; records `CalendarEvent`, `ReminderItem`, `MailHeader`, `NowPlaying`, `Recurrence` |
| `mac_mcp/` | `MacMcpServer` | the Mac tools as a stdio MCP server: `MacMcpConfig` (one YAML file over the `automation` defaults, folders and deny list), the send tools of `mac/` (the `confirm` code of `SendApproval`; `SEND_TOOLS` carry `destructiveHint` and `openWorldHint`), `MacMcpServer` (builds `Mac` over one `ReadCheck`, serves through `mcp.server.stdio`); `python -m jarvis.mac_mcp` and the script `jarvis-mac-mcp` start it |
| `memory/` | `MemoryStore` | the SQLite database and the migrator, `TurnLog` (every turn, indexed in `turn_fts`), `MemoryEdits` (the replace, append, delete and section operations of a reflector reply, each applied once or skipped with an INFO line), `MemoryFolder` (`data/memory/MEMORY.md` with its Facts, Standing preferences, Recent and corrections sections checked on write, the owned-skills list `skills.json`, and the skills in `memory_file.skills_dir`: new skills join the owned list, an owner's skill changes only on his instruction), `ThreadFolder` (`data/memory/threads/open/<slug>.md` and `closed/<slug>.md`, the `Thread` model, the thread index of the session prompt, atomic creates and replaces, a move between the folders), `PauseLog`, `ConversationStore`, `ProposalStore`, `KvStore`, `SdkRunLog`, `LexiconStore`, `PersonStore` (the owner's name), `Embedder` (one worker thread, `embedder`, runs every load and every embedding of the process one at a time: `await embed(texts)` for loop code, `embed_texts(texts)` for synchronous callers, which wait for the worker, `load_async`, `close`), `kept_turns`, the transcript renderer, read-back |
| `personality/` | `Personality` | the constitution (`CoreCharacter`: the essay of the preset file `config/presets/<preset>.md`, `{owner}` and `{name}` filled at each read), `Preset` (a preset under `config/presets/`: front matter with the aliases, then the essay), `preset_path` and `default_preferences_path` (the two files of a preset, side by side), `StandingSections` (`text()`: the defaults file whole under `# How you speak and act by default`, then MEMORY.md whole under `# What you remember about <owner>`, each left out while empty), `OwnerName` (the owner's name and label), `display` (the labels of lines), time sense, the prompt library (`{include: <name>}` lines) |
| `reflex/` | `Reflex` | the first sound of a reply, in two stages: `await Reflex.opener(text, previous_line, utterance_id)` has `ReflexInput` cut the assistant's previous line and the owner's words into embedding texts (a `ReflexSegments`) and embeds them in one awaited `Embedder.embed` call (`mlx-community/embeddinggemma-300m-bf16` on MLX, the `CLASSIFICATION` prefix; typed lines run no reflex), the previous line first. `ReflexFeatures.vector(previous, user)` makes the 3,073-value vector both heads read: the mean, the last and the elementwise maximum of the owner's sentence vectors, the vector of the previous line (zeros when there is none) and the flag `has_previous`. `ReflexHead` holds one softmax over a hidden layer of 256 units with GELU (`w1`, `b1`; a weight file without them is a linear softmax) and an output layer (`reflex_gate.npz`: the labels `silence` and `speak`; `reflex_head.npz`: every class of the preset, 26 with `silence_backchannel`); the gate's speak probability at `reflex.gate_threshold` or above passes the utterance to the class head, whose probabilities over the speaking classes are renormalised. The top class plays a phrase from `ReflexPhrases` when its probability reaches `reflex.class_threshold`, and the fallback phrase of the speaking family with the highest summed probability plays below it. `ReflexPhrases` reads `config/presets/<preset>.reflex.yaml`: `classes`, each with a `family` (done, now, wait or silence) and its phrases (a language, a time window and a length; a `silence` class has none; an utterance of at least `reflex.long_words` words draws the `long` phrase of its class where it has one; the phrases address the owner as "sir"), and `fallbacks`, one phrase per speaking family. The result is an `Opener`. `previous_line` is the stored text of the conversation's last assistant turn (`TurnContext.previous_line`), or None. Each call logs one DEBUG line (`utt`, `text`, `prev`, `speak`, `class`, `p`, `phrase`, `took_s`). `python -m tools.train_reflex` writes both heads from `<data>/reflex/v31/` (`synth_sharp.jsonl`, `synth_cut.jsonl`, `synth_twins.jsonl`, `synth_long.jsonl`, `real_sharp.jsonl`; embeddings cached in `train_emb.npz`; one torch net with a shared hidden layer of 256 units, a gate unit and a class layer, AdamW, dropout 0.2, up to 40 epochs with early stopping on a tenth of the synthetic groups, the real rows at half the training weight, torch threads 4; the gate threshold from a GroupKFold(5) over the real rows' groups at 5% false openers); `ReflexInput(name, aliases).segments(previous_line, text)` turns the assistant's previous line and the owner's words into the texts Gemma embeds (a `ReflexSegments`: `previous`, the `CLASSIFICATION` text of the previous line's last 60 words or None, and `user`, the texts of the owner's sentence segments from the window of the first 175 and the last 175 words (`EmbedWindow(350)`), sentences over 40 words cut into 25-word chunks, at most 8 segments; aliases of the name read as the name); `tools/reflex/` rebuilds the v3 data under `<data>/reflex/v3/` and the v3.1 data under `<data>/reflex/v31/` (its README lists the order: `build_real.py`, `generate.py`, `validate.py`, `drafts_cut.py`, then the `v31_*` modules: vote, topup, build, sharp, twins, longs; `briefs/` holds the generator briefs, `rows.py` the row schema and the `{A}` / `{U}` fill, `common.py` the 25 classes of v3 and their definitions (`silence_backchannel` joins them in the `v31_*` modules); `ReflexPhrases` loads the preset file whose models sit one per file: `Phrase`, `Fallbacks`, `HeadClass`, `PresetFile`). `Responder._listen_run` passes the opener to `ResponderSession.stream`, which opens a `queued` ledger line (`SpeechLedger.inject`) and sends the owner line with `shouldQuery` false, waits for the CLI's zero-turn `ResultMessage`, then an assistant `speak` tool_use and a user tool_result `queued as S<n>` (`SdkSession.ask(..., injected)`; an interrupt before the acknowledgement ends the `ask()` with nothing written, and `point` skips the CLI's echo of the injected call), so System 1's turn starts behind the opener; the opener's unit reaches the reply with the query's first message, after the CLI accepted it; the opener plays first when `turns.commit_silence_s` of silence commits the turn, from the clip `SpeechOutput.keep` rendered at startup, and leaves with the draft when the owner speaks inside that window (D-560) |
| `sdk/` | `ClaudeGateway` | every Claude session: options (`safe` or `auto`), `ClientFactory` (read and write roots, deny patterns, the settings file, `ToolSearch` with `ENABLE_TOOL_SEARCH`, the loop guard), `FolderPolicyHook` (reads, writes and credential paths bounded), `ChromeHook` (opens Chrome before the first browser call), `CommitGateHook` (holds each tool call of System 1 other than `speak` and `ToolSearch` until its reply's turn commits, `COMMIT_WAIT_S`), `WorkerPolicy` (the settings file with the deny rules; the data folder closed except `workspace`, read at each call; `PathsConfig.workspace_dir`), `SessionFiles` (the session transcripts of one working folder: delete one by id, clear all; D-508), `SdkSession.point` (the session id and uuid of the end of the latest completed step: a main-thread assistant message with no tool call and some block beyond thinking, or the tool-result message that answers the last open call; messages read after `interrupt()` leave it; `steps` lists each completed step of the latest query as an `SdkStep` (its point and the tool calls answered up to it); `keep_prompt()` puts the latest prompt echo first in `steps`; D-569, D-570), `ReadCheck` (whether a session may read or write a path, answered by the rules of its `FolderPolicyHook`), `PromptEcho`, `RollingHandover`, metering, the usage gate, tool results as `ToolOutcome`, budgets |
| `signals/` | — | the paradigm's line format: `SignalRenderer`, `SignalParser`, `ReplyReader` |
| `speech/` | `SpeechOutput` | the TTS calls of Pocket TTS or Qwen3-TTS, one per group of queued clauses (the first clause of an utterance alone, then the queued clauses of its lane up to the next paragraph break), with a silence of `speech.paragraph_pause_s` before the first call after a paragraph break; `SpeechOutput.keep` (renders a text once into a kept clip that a clause of that text plays without an engine call; `AppLifecycle` keeps every reflex phrase as a background task after startup, rendered on the single TTS thread, one clip after another), the two-lane player with its `PlaybackChanged` edges and per-clause `ClauseState`, `utterance_cut` (the cut of an utterance from its clauses' states, naming the `speak` call it fell in), `SpeechOutput.unplayed_s` (the estimated audio still to play, which paces the `speak` tool), `WindowedPass` (transcribes long audio in consecutive windows joined on the utterance clock), `Cues` (the on sound, `listen.wake_sound`, and the off sound, `listen.off_sound` or the on sound a minor third lower, played at the owner's switches), the text-mode stand-in `TextSpeechOutput` (the live area shows each clause as it arrives; the writer receives the whole reply as one entry), `SpeechRouter` (implements `SpeechOutputPort`; `say` is the one show-or-speak switch, handing each reply to `TextSpeechOutput` while `TypedMode.on` and to Pocket TTS on a spoken turn) |
| `turns/` | `TurnController` | System 1's turn layer: turn states, end of turn, `SpeakerRuns` (each final as one run of the owner), `final_slice.py` (`final_since`), the commit sequence that writes the committed turn and passes the VAD stop time to `Responder.mind`, `SpokenReply`, `drop_answer_units` (`answer_queue.py`), barge-in, the backchannel guard, the proposal queue and gate with the interjection for a finished Claude Code session and status lines, the riders, pause records; a typed answer records its assistant turn on the text channel; `TurnController.final_carries_stop()` is true in `user_speaking` with no backchannel verdict pending, and `SpeechInput` reads it through `turn_text_only` (`app/voice_builder.py`) to skip the stop-edge drain (D-556) |
| `ui/` | `TerminalUI` | the Textual brain view (the `soc_die` plate, `StatusBar` with its audio, mind and hands slots, the Brain page, the Transcript page (labelled turns; Jarvis's reply in progress appears as his entry from the first `ClauseStarted` of an utterance, grows with each clause, revealed word by word at the speaking rate (`UiSources.chars_per_s` estimates a clause whose seconds are unknown), shows each `speak` line as a paragraph and gives way in place to the recorded turn; collapsible tool blocks drawn from `ToolCalled` as System 1 calls the tool and completed by `ToolAnswered`; an agent tool block names its core and the `agent_start` block shows the agent's outcome) and the Tasks page (`TasksPane`: `TaskPicker` holds a `TaskCard` per agent with a core, equal-slot frames in two independent columns (`columns_for`, odd cores left, even right) or one, and a `TaskRow` per recent agent in the grouped Recent inbox, with one selection (a click selects, a double-click or Enter opens; Ctrl-O expands; Ctrl-X, Ctrl-K and Delete act on it); `AgentRecord.heading` is the title every card, row, header and list line shows; `TurnBlock` draws the label column of a transcript turn, `RowTexts` keeps the logical text behind the transcript's rows and `SelectionCopier` puts the mouse selection on the clipboard (`UiSources.clipboard`), `BriefBlock` posts the click on the agent view's Brief and `SnapTabs` moves the tab underline in 0.15 s and `terminal_text.clean` strips control sequences from tool text; `AgentSummaries` reads each card's activity lines from `AgentOutput`; an opened agent shows in `AgentView` in the same pane, its text drawn by `MarkdownWords` (`latex_text.py`, LaTeX to Unicode through `unicodeit`); fed by `UiSources.agents`), `VIEWS = ["brain", "transcript", "tasks"]`) and the prompt_toolkit line UI |
| `sessions/` | `Sessions` | the bridge to the owner's Claude Code sessions: `SessionRegistry` (the live sessions of the owner's terminal and editor clients from the registry files, every Agent SDK entrypoint left out), `SessionTranscript` (final reports and their ids), `SessionMessenger` (writes a line headed `Message from Jarvis, for <owner>:` to a session's socket), `SessionWatcher` (`watch(session, until)` holds one watch per session, `reply` for its next reply text and `idle` for its busy to idle flip; each fires once and publishes `SessionFinished`, and `SessionBridgeFault` once per distinct cause), `SessionIndex` (the owner's stored sessions of Claude Code clients, every Agent SDK entrypoint left out, under the projects folder, `<claude.config_dir>/projects` when set, newest first by file time, each a `RecentSession`), `SessionTools` (read tools `list_sessions`, `sessions_recent`, `read_session` and `watch_session`; send tools `message_session` and `interrupt_session`, which only write, at once), with `RegistryEntry`, `ProcessCheck`, `TranscriptLine` and `SessionFormatError`; `MindBuilder` builds it when `sessions.enabled` and gives System 1 every tool, `AppLifecycle` runs it |
| `skills/` | `Skills` | the skills of the bundled plugin `plugin/` (`BUNDLED_PLUGIN`, with `.claude-plugin/plugin.json` named `jarvis`: `landau-thinking`, `skill-template`) and of the owner's plugin root `skills.owner_plugin_dir` (default `data/plugin`): `plugins` lists the plugin roots a session loads; `listing` writes the "## Your skills" section of the responder session and agent prompts (`CoreLayers.skills`), one `<plugin>:<skill>` line per skill |

Configuration and prompts live outside `src/`: `config/jarvis.yaml` (every default),
`config/local.yaml` (the owner's override, gitignored, loaded by itself; `--config` names another
file), `config/presets/*.md` (the character presets; `personality.preset` names the one in use, and
`<preset>.preferences.md` beside it holds the default standing preferences),
`config/lexicon.yaml` and `config/prompts/*.md` (one prompt per
role, `{owner}` and `{name}` substituted by `PromptLibrary`). The prompts form a tree of shared
files that role prompts pull in with `{include: <name>}`: `jarvis.md` (who Jarvis and the owner
are and Jarvis's parts, read by every role), `paradigm.md` (the line grammar and the signal tags,
read by System 1 and the handover summary), `decision_making.md` (System 1 and the agents) and
`memory_shape.md` (the memory file's sections, read by the reflector and the memory seed). Each
piece of information sits in one file (`responder.md` holds how System 1 speaks and acts,
`agent.md` how an agent works a task: scope as the deliverable, assumptions stated, results in
files, a faithful report, and its write tools inside Jarvis's root under `claude.permissions: auto`);
`Reflector` sends the character essay, the rendered `responder.md` (its `{tool_summary}` line
removed) and the default preferences in its message under `# The character`, `# The responder
brief` and `# How you speak and act by default`, the fixed texts it builds on, and every thread whole under `# The threads`; a tool's description says what the tool does, and a
prompt names a tool where the conversation shapes its use. Runtime state is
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
   block with Silero (`vad_model.py`, `vad_hysteresis.py`, which logs `VAD onset opened` and `VAD onset abandoned` with the
   candidate's peak probability), opens an utterance with pre-roll
   (`utterance_buffer.py`) and streams 0.5 s chunks to Parakeet on the `stt` thread
   (`streaming_transcriber.py`). It publishes `VadFrame`, `SpeechStarted`, `SpeechStopped`, raw
   `PartialTranscript`s and, at each VAD stop edge, `SpeechSegment` (the segment's 16 kHz samples
   from `utterance_buffer.py`). Every voice is the owner's: `turns/speaker_runs.py` makes each
   final one run of the owner.
2. **Following the owner.** `turns/turn_controller.py` subscribes to these events and hands them to
   `turns/utterance_tracker.py`. After `turns.start_silence_s` of silence the state is
   `user_paused`: the tracker reads `SpeechInput.transcript()` (the sentences fixed so far plus
   the remainder) and calls `Responder.listen` with the words said since the previous piece
   (`SpeakerRuns.piece`). Every submission is a draft until the turn commits (D-563): a piece cuts
   the draft that writes and takes the session fork rewound to the anchor (the end of the last
   committed turn), whose first message holds the whole utterance since the anchor (`Reply.since`,
   `Reply.since_anchor`); the reflex judges that whole utterance. A tool call of the draft other
   than `speak` and `ToolSearch` waits at `sdk/commit_gate_hook.py` (`CommitGateHook`, installed
   through `ClientFactory`'s `gate`) for `Reply.cleared()`: `Responder.mind()` decides it True at
   the commit, a later piece or a cut decides it False and the hook denies the call. The turn
   commits once a speech sentence waits in the reply or the reply reaches a tool call and the
   silence reaches `turns.commit_silence_s`. A reply of `<|nothing|>` holds the utterance open in `user_thinking`. The owner's words over a
   committed reply (a voice barge-in, a speech start before the answer's audio, the key, addressed
   typed text) stop it the moment they arrive (D-570): `ReplyRunner.stop` stops playback and
   `Responder.stop(cut)` marks the lines the cut shows played, closes the reply's tool gate (every
   later tool call of the reply is denied) and returns; a responder task lets the executing tool
   call answer (`ResponderSession.interrupt_after_step`, at most `turns.step_wait_s`), interrupts
   the reply and continues the conversation on a fork of the session resumed at
   `ResponderSession.kept_point`, the latest step that completed an action or whose speech played
   in full, while hearing, ticks and typed text go on and the next query waits for the task
   (`Responder.stopped`). A committed reply that has not reached its stream is cancelled and
   sends no query. The speech lines after the point leave the ledger and the reply's `[Said aloud]` line holds the words the room
   heard. The anchor of the next draft chain is that point.
3. **Commit.** `turns/commit_sequence.py` `CommitSequence.commit` enters `answer_speaking` and runs
   `voice()` as the current reply (`reply_runner.py`). `voice()` closes the utterance on the
   whole transcript (`SpeechInput.close`) and runs `Responder.mind()`, which releases the
   listening reply that carries the turn's utterance, and otherwise assembles the turn's context
   (`ContextAssembler.for_turn`). `turns/turn_recorder.py` writes the user `TurnRecord` as the
   owner's.
4. **System 1.** `brain/responder.py` `Responder.mind(turn)` streams the answer. System 1 (role
   `responder`, the model of `claude.roles.responder` (Sonnet by default, or a full model id) at
   `responder.effort` medium, `brain/responder_session.py`, thinking set by `responder.thinking`
   (adaptive by default), auto-compaction off, its `jarvis` tools behind `ToolSearch` when
   `responder.tool_search` is on) reads the turn as paradigm lines: the `[Context]` lines, the
   owner's speech line and `[Hearing]` (`brain/hearing_notes.py`); the conversation's spoken
   record opens it. System 1 speaks through its `speak` tool, one paragraph per call: the `text` of
   a call is spoken sentence by sentence as the call is written, each unit tagged with the call's
   speech id, and text outside `speak` is silent (D-558). It replies
   `<|nothing|>` as its whole text when the speech is meant for someone else or adds nothing. Longer work goes to
   agents. Under `claude.permissions: auto` System 1 holds the Claude Code default tools (D-504;
   `sdk/client_factory.py` disallows `LONG_WORK_TOOLS` for System 1 and the agents in both modes and sets `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`). `brain/exchange.py` publishes
   `ExchangeRecorded` with the reply's speech, context and `[Action]` lines when its generation
   ends; `Responder` publishes `ToolCalled` for each tool call as it is issued and `ToolAnswered`
   when its result returns, held while the call's listening reply is undecided and dropped when
   that reply is superseded.
5. **The voice.** `voice/voice.py` reads each `AnswerUnit` of the reply with
   `signals/reply_reader.py` and yields one `SpokenClause` per sentence, in arrival order, each
   carrying the speech id of its unit.
6. **Speech.** `turns/spoken_reply.py` pumps the units into speech output:
   `speech/pocket_tts_engine.py` synthesises each group of clauses on the `tts` thread and
   `speech/audio_player.py` plays it whole and publishes `PlaybackChanged` at the edges where
   samples reach the device.
7. **Recording.** `CommitSequence._record` writes the assistant turn: the spoken words as its
   text, the latency from the last word to the first audio, and `addressee_id`. `TurnLog`
   (`memory/turn_log.py`) stores it with its vector and read-back, and `TurnRecorded` goes out on
   the bus. A `<|nothing|>` reply writes no assistant turn.
8. **Proactive speech.** A finished Claude Code session (`SessionFinished`), a send's outcome
   (`[Status]`) and a due intention become `SpeechProposal`s, delivered the moment the turn state
   is idle (`turns/interjection.py`), and System 1 answers each; a notice that arrives while the
   owner speaks or pauses rides with his next query as one of `Riders` (`turns/riders.py`, built
   in `app/mind_builder.py` and shared by the responder and the proposal queue), its lines first,
   and leaves the queue as delivered once that query reached the session (D-457). A speech start
   while an interjection runs, before its first audio, holds it: the controller cuts it, starts
   the owner's utterance, and the next query opens with a `[Context]` line that the reply stayed
   unheard.
9. **The conversation.** The responder's lines roll inside one session; near 500,000 tokens a
   background handover (`sdk/rolling_handover.py`, `brain/conversation_summarizer.py`) seeds a
   new session with a summary and the last 128,000 tokens (D-039). The session and the conversation live from the first
   touch of a run until shutdown or the handover: the responder publishes `SessionHandedOver` as
   each handover swaps in its session, and `ConversationClock` (`turns/conversation_clock.py`) ends
   the conversation there and at shutdown; the next touch opens the next one.

A reply whose stream raises is logged and recorded as failed; a turn that spoke nothing stays
silent. Every reply returns the controller to `idle`.

Barge-in: an empty Enter publishes `StopRequested`; `turns/interruption.py` cuts the reply
(`ReplyRunner.stop`: stop playback, then `Responder.stop` interrupts the mind and rewinds the
session). Speech while Jarvis holds
the floor and nothing plays goes to `turns/backchannel_guard.py` first, which times it: stopped
within `turns.backchannel_ms`, it is complete after `backchannel_settle_ms`, and its words steer a
generating reply as an `owner_words` injection (the owner's `[Person]` line, written as the
owner's user turn); a wordless sound leaves the turn with Jarvis; longer speech is a barge-in.

## 3. The event bus

`bus/event_bus.py`: `publish(event)` on the loop, `publish_threadsafe(event)` and `call_soon(callback, *args)` from other threads,
`subscribe(*types, queue_size=None)` returning an async-iterable `Subscription` (bounded store,
default 256; at the bound the oldest lossy event drops and a control event is held past the
bound, each with one warning per minute). An event class sets `lossy: ClassVar[bool] = True` when it is telemetry (`VadFrame`,
`PartialTranscript`). Matching is by `isinstance`. Every event
is a frozen pydantic model in `contracts/events/`, one per file, deriving from `Event` (`ts`, and the class attribute `lossy`).

| Event | Publisher | Subscribers |
|---|---|---|
| `VadFrame`, `SpeechStarted`, `SpeechStopped`, `PartialTranscript` | `SpeechInput` | `TurnController`; `Responder` (`SpeechStarted`: opens a session fork); the UIs for partials and VAD |
| `SpeechSegment` | `SpeechInput` (at each VAD stop edge), `MutedNameSearch` (the segment carrying a wake) | — |
| `PlaybackChanged` | `AudioPlayer`, `TextSpeechOutput` | `JarvisTui` (the SPEAKING state) |
| `SystemStatusChanged` | `Startup`, `Shutdown` | `JarvisTui` (the systems list and strip, the status bar) |
| `FinalTranscript` | `SpeechInput.flush` | `HearingNotes` |
| `TurnStateChanged` | `TurnStateMachine` | `JarvisTui` |
| `TurnRecorded` | `TurnRecorder` | UIs, `Listening` |
| `UserTextSubmitted`, `StopRequested` | the UIs | `TurnController` |
| `SessionFinished`, `SessionBridgeFault` | `SessionWatcher` | `TurnController` (a `session` proposal) |
| `ProposalResolved` | `ProposalQueue` | `MemoryStore`, `JarvisTui` |
| `QueueNoted` | `TurnController` | — |
| `TurnProvisional` (carries the end time of its last word), `TurnWithdrawn` | `UtteranceTracker` (the first at each piece, with the words of the turn, the second at a resume or a dropped utterance) | — |
| `TurnReceived` (the utterance System 1 has received) | `Responder` (once per query at its first thinking, text or tool event) | `JarvisTui` (the provisional line turns full colour) |
| `AgentChanged` (with `core`, None once the agent is recent), `AgentFinished`, `AgentAsked` | `Agents` | `Responder` (`AgentChanged`: the running count), `TurnController` (`AgentFinished`, `AgentAsked`: an `agent` proposal that waits a day for the floor and reaches System 1 as an `[Agent <name>]` line through `inject()`) |
| `AgentOutput` | `Agent` | — |
| `ToolCalled` (`call_id`, `name`, `args`), `ToolAnswered` (`call_id`, `result`, `failed`) | `Responder` (each main-thread tool call but `speak` as it is issued and when its result returns; a call open at the end of its query is answered `Interrupted`; a listening reply's events publish at its release, or drop when it is superseded) | `JarvisTui` |
| `ExchangeRecorded` | `Exchange` | `ExchangeSummarizer` (a background `exchange` query per exchange with tool calls, stored in `exchange_summaries`), `HealthBeat` |
| `MindActivity` (`generating`, `tool`, `agents`) | `Responder` (each change of "a generation runs", "a tool call runs" or the running agent count of `AgentChanged`) | the status bar |
| `ConversationStarted` | `ConversationClock` | `JarvisTui` |
| `ConversationEnded` | `ConversationClock` | `Responder` (the conversation id) |
| `SessionHandedOver` | `Responder` | `ConversationClock` |
| `SdkRunRecorded` | `SdkSession` | `JarvisTui` |
| `ListeningChanged` | `Listening` | `JarvisTui`, `Cues` (the on and off sounds), `Transcription` (an opening ends the recording) |
| `VoiceBargeIn` | `SpeechInput` (speech over playback that passes the foreground gate for `audio.barge_in_ms`) | `TurnController` (takes the turn at the onset) |
| `MuteToggleRequested` | `GlobalKeys` | `JarvisTui` |
| `TranscriptionToggleRequested` | `GlobalKeys` | `Transcription` |
| `TranscriptionChanged` | `Transcription` | `Cues` |
| `ClauseStarted` | `AudioPlayer`, `TextSpeechOutput` | `BrainReducer` |
| `NameHeard` | `SpeechInput` | `Listening`; `TurnController` (a name that cuts the reply) |

The hot audio path uses direct awaited calls inside `turns/` (`flush`, `say`, `stop`, `respond`),
so one owner sequences everything that reaches the speaker. The bus carries perception,
lifecycle, session notices, UI input and bookkeeping.

## 4. Ports and adding a component

Ports are `typing.Protocol` classes in `contracts/ports/`, one per file, so components build and
test against each other with fakes.

| Port | Methods | Implemented by |
|---|---|---|
| `SpeechInputPort` | `load`, `open`, `set_muted`, `set_echo_listening`, `recent_audio`, `flush`, `abandon` | `SpeechInput` |
| `SpeechOutputPort` | `say`, `keep`, `stop`, `is_playing`, `speaking`, `audio_started`, `unplayed_s`, `current_clause_text`, `current_clause_progress` | `SpeechOutput`, `TextSpeechOutput` |
| `ResponderPort` | `listen`, `stop`, `lines_played`, `mind`, `inject`, `steer`, `heard_last`, `generating`, `voice`, `connection_line`, `last_injected_ids`, `last_humour_types` | `Responder` |
| `ClauseSpeakerPort` | `speak`, `last_humour_types` | `Voice` |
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
5. Writes: through a store in `memory/` that reads back what it wrote (`memory/read_back.py`) and
   a new write location in `Preflight.write_locations`.
6. Wiring: in the one builder of its concern under `app/` (`CoreBuilder`, `ToolsBuilder`,
   `MindBuilder`, `VoiceBuilder`), the component set on `AppParts`, with a
   load step registered under the system's name
   (`Startup.register(system, step, close)`, or `register_open` for a step that waits for the mind
   and the voice) and a close step registered with `Shutdown.register`; the registration publishes
   the system's `SystemStatusChanged` phases, which the UI lists. A helper process
   (a child that Jarvis starts, feeds one spec and hears events from) is a module whose `main`
   builds a `HelperChannel`, reads the spec, writes `ready` and then events, and ends at
   `wait_closed`; the owner builds `Helper(name, module, spec, log_path, on_ready, on_failed, ...)`
   and calls `Helper.start` and `Helper.close`, with `Startup.fail` as the `on_failed` report. The
   module imports only what its own work needs, and its package `__init__.py` exports its class
   lazily, so the child loads only those imports; its lifecycle tests start a stand-in module
   (`tests/fakes/stand_in_helper.py`).
7. The UI learns of it through bus events only.
8. Prompts: a prompt file pulls in the shared files it needs with `{include: <name>}` lines,
   such as `{include: paradigm}`; every rule is a positive
   statement (`tests/personality/test_prompt_phrasing.py` lists the reviewed exceptions); context
   builders write lines through `SignalRenderer`, and every model reply passes through
   `ReplyReader`.

## 5. Memory schema and ownership

One SQLite file, `data/jarvis.db` (WAL, sqlite-vec, FTS5), schema version 17 in
`memory/schema.sql`, migrated by `memory/migrator.py` with a verified snapshot (D-027). The schema
also holds the tables of the parts at the tag `full-jarvis-2026-11-26`; the lean Jarvis writes the
tables below. Every call runs on the `db` thread through `Database.run(fn)`;
`Database.transaction()` and `MemoryStore.pass_scope(...)` make a write one transaction.

| Tables | Written by | Notes |
|---|---|---|
| `persons`, `person_names` | `PersonStore` | the owner is person `owner`; `OwnerName` reads and writes his name |
| `turns`, `turn_fts`, `lexicon_events`, `humour_attempts` | `TurnLog.append` | through `TurnRecorder`; every user turn is the owner's; `off_record` marks turns off the record (`RecordTools`' span) and user turns answered `<|nothing|>`, which `kept_turns` leaves out of every pass |
| `pauses` | `PauseLog` | through `PauseRecorder` |
| `conversations` | `ConversationStore` | one row per conversation |
| `intentions` | `IntentionStore` | what Jarvis holds to do later: kind `say`, `check`, `night` or `curiosity`, trigger `clock`, `cue`, `both`, `night` or `curiosity`, and `task_id` on a night question |
| `sdk_runs` | `SdkRunLog` | every `SdkSession` |
| `proposals` | `ProposalStore` | `ProposalQueue` |
| `lexicon_terms`, `lexicon_aliases`, `lexicon_revisions` | `LexiconStore` | the lexicon; terms belong to person `shared` |
| `exchange_summaries` | `ExchangeLog` | one summary of the tool calls per fixed exchange, keyed by the event's `turn_id` |
| `kv` | `KvStore` | watermarks and stamps |

Rules: every store that writes turns or lexicon rows reads them back column by column before the
commit and raises `LostWriteError` on a mismatch.

## 6. Claude sessions

Invariants (CLAUDE.md, `sdk/client_factory.py`): every session opens through `ClientFactory` with
`strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `setting_sources=[]`,
`--no-session-persistence` and `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` for every role but
`responder`, whose transcript persists for its forks and is deleted when its session ends
(D-492, D-508), and `agent`, whose transcript persists
for `resume` (D-505), absolute paths for the system
prompt and working directory (a relative one raises), and `FolderPolicyHook` on the file tools when
the options name read roots. Under `claude.permissions: safe` (the shipped default) every session
opens at `permission_mode="dontAsk"` with the four mutating built-ins disallowed. Under `auto` the
`responder` role opens at `permission_mode="auto"`; it adds the
mutating built-ins and writes in Jarvis's root outside the deny list (`add_dirs`); the `agent` role
writes there as well, through the write roots `Agents` receives. With `responder.tool_search` on, the session holds `ToolSearch` and sets
`ENABLE_TOOL_SEARCH=true`, so the schemas of the `jarvis` tools load on demand. Every
session loads the bundled plugin `plugin/` and, the owner's
plugin through `plugins`, and holds the `Skill` tool; the reflector reads `landau-thinking` and
`skill-template` from the bundled plugin and writes learned skills to `<skills.owner_plugin_dir>/skills` (default `data/plugin`). The settings file from `WorkerPolicy` holds the deny rules, and
`sdk/read_check.py` answers the Mac tools' reads and writes by the same rules (D-479). Each
`SdkSession` meters its runs into `sdk_runs` and publishes `SdkRunRecorded`; `BudgetLedger` refuses
a role past its daily cap. Effort is fixed per client.

| Role | Model | Effort | Used by | Session cap key |
|---|---|---|---|---|
| `responder` | Sonnet (any alias or full model id) | `responder.effort` medium, `responder.thinking` adaptive (default) or disabled, auto-compaction off | `ResponderSession` (System 1, mind and voice) | none |
| `summary` | Sonnet | low | `ConversationSummarizer` (the handover summary) | `responder.summary_budget_usd` |
| `exchange` | Haiku | low | `ExchangeSummarizer` (the summary of an exchange's tool calls, one query per exchange) | `responder.exchange_budget_usd` |
| `probe` | Haiku | low | `UsageGate` (the usage probe) | `usage.probe_budget_usd` |
| `agent` | `agents.model` | `agents.effort`; `permission_mode="auto"`, the tools of `AgentOpener` with `Write`, `Edit`, `NotebookEdit` under `auto`, `LONG_WORK_TOOLS` closed, `resume` | `AgentOpener` (Jarvis's agents, D-505) | none |

Models come from `claude.roles`; daily caps from `budget.daily_usd`. Caps are runaway guards
(D-040). Tests replace the gateway with `tests/fakes/fake_gateway.py`.

## 7. Configuration and its readers

`JarvisConfig.load(defaults, override)` reads `config/jarvis.yaml` and merges the override file
key by key; the CLI passes the `--config` file when given, else `config/local.yaml` when it exists.
Paths resolve to absolute paths against the working directory. The app passes each section to the
classes that read it:

| Section | Read by |
|---|---|
| `paths` | `cli.py`, the builders of `app/` and `AppLifecycle`, `Preflight`, `ModelFetcher`, `MemoryStore`, `ContextAssembler`, `BodyFacts`, `Brain`, `ToolsBuilder` (the root of `ReadCheck`), `Lexicon` |
| `access` | `WorkerPolicy` (`deny_read`), `ToolsBuilder` (the deny list of `ReadCheck`), every session's `FolderPolicyHook` and settings file |
| `claude` | `ClientFactory` (roles, `config_dir`, `permissions`), `ToolsBuilder` (`permissions`), `Preflight`, `BodyFacts` |
| `audio` | `SpeechInput`, `HalfDuplex`, `HearingNotes` (`unsure_confidence`), `BodyFacts` |
| `listen` | `Listening`, `NameGate`, `SpeechInput` and `MutedNameSearch` (the wake path and the muted window) |
| `speech` | `SpeechOutput` (`paragraph_pause_s` and `paragraph_pause_sd_s`, the silence between two paragraphs of a reply, drawn less the time the lane has been idle; `speak_queue_s`, the most unplayed audio queued `speak` lines hold; `pocket_chars_per_s` and `qwen_chars_per_s`, the speaking rates that place a cut inside a group still being synthesised) |
| `tts` | `SpeechOutput` (`engine`, `voice`, `pocket_volume_db`, `qwen_volume_db`, the output stream, and the Qwen model that `qwen_size` selects, `voices_dir`, `qwen_voice` and the streaming interval through `QwenTtsEngine`), `TextSpeechOutput`, `ModelFetcher`, `BodyFacts` |
| `turns` | `TurnController` and its parts (`UtteranceTracker` with `start_silence_s`, `commit_silence_s` (the floor: `advance` commits a turn only after this silence, whatever System 1 has answered, except on the `<|nothing|>` path) and `silent_close_s`, `PauseRecorder`, `BackchannelGuard`, `ConversationClock`), `FusionRule`, `LoopWatch` (`turns.loop_stall_s`), `Responder` waits at most `turns.step_wait_s` for an executing tool call before the interrupt of a committed reply |
| `reflex` | `Reflex` via `MindBuilder` (`enabled`; `gate_threshold`, the speak probability the gate reaches before the reflex opens a reply; `class_threshold`, the probability the top speaking class reaches before its phrase plays, 0.4; `long_words`, 30) |
| `responder` | `ResponderSession` (effort, `read_files`, `tool_search`), `ToolsBuilder`, `Responder` (handover thresholds, warm-up, connection line), `BodyFacts` (effort), `Brain` (summary cap) |
| `automation` | `Mac` (the switches, timeouts), `ChromeOpener` and `ChromeBridge` (`chrome_bundle`, `chrome_ready_s`, `poll_s`), `EventStore` (`eventkit_timeout_s`) |
| `memory` | `MemoryStore` |
| `lexicon` | `Lexicon`, `LexiconMatcher` |
| `skills` | `Skills` (`owner_plugin_dir`), `ToolsBuilder` |
| `agents` | `Agents` (`max_running`, `model`, `effort`), `AgentOpener` (`tool_search`), `AgentTools` (`read_count`, `read_max`, `read_chars`) |
| `logging` | `LogSetup` (the sinks, the retention sweep and the run's starting line), `LogRotation`, `LogRetention`, `LoggingConfig`; the bus writes `Event: type=…` lines at DEBUG (`bus/event_bus.py`, `describe`); helper stderr lines at DEBUG (`HelperProcess`) |
| `budget` | `ClaudeGateway` through `BudgetLedger` |
| `usage` | `ClaudeGateway` (`probe`), `UsageGate` (the probe cadence and the two refusal lines) |
| `ui` | `TerminalUI`, `JarvisTui`, `StatusBar`, `LineUI` |
| `time` | `Personality` (`TimeSense`), `MemoryStore` |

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
  Pocket TTS, the embedder),
  `sdk` makes a live Claude call (the `test_live_*.py` files), `perf` is sensitive to machine load (the brain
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
`playback` edges, per-commit first-sound latency and the turn log. Without `--data-dir` the run uses the configured data directory.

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

The lean Jarvis (D-477 to D-479, `plans/lean.md` package P1) is one System 1 session that listens,
speaks, acts through the Mac tools behind `ToolSearch` and hands long work to Claude Code subagents;
the full design lives at the tag `full-jarvis-2026-11-26`. The last section of
`.claude/memory/` states the current step, and `docs/BACKLOG.md` lists every idea waiting for
a later round.

## Developer tools

`tools/` holds developer tools, run from the repository root as `uv run python -m tools.<name>`.
`tools/reflex/` is the reflex data pipeline; `tools/reflex/README.md` lists the commands in order. Every script takes `--data` (default `data/`) and works in `<data>/reflex/v3/`: `build_real` writes `real.jsonl`, `generate` writes `synth_raw.jsonl`, `validate dedup|votes|build` writes `synth.jsonl`, `drafts_cut` writes `synth_cut.jsonl`.
`tools/echo_check/` is the echo measurement (`EchoCheck`), run once by the owner to set the
canceller's shipped defaults: `uv run python -m tools.echo_check` plays one sentence with Jarvis
stopped while the owner stays quiet, and once more while he says "Jarvis, what time is it" over
it, through the plain microphone, after a quiet room and his voice alone. The recordings and `report.md` land in `data/echo_check/<YYYYMMDD-HHMMSS>/`; the
report holds the echo level that remains after each echo canceller and whether "Jarvis" is heard
over playback. `--analyse DIR` analyses a recorded folder again. The tool
needs the microphone and speaker permission of the Terminal and the group installed by
`uv sync --group echo`. Its classes: `DuplexRecorder` (one duplex `sounddevice` stream that plays
a signal and records the microphone with the played samples and the hardware lag), `CueTimeline` (cues at
set times of a recording), `EchoCanceller` (WebRTC AEC3 through the `pywebrtc-audio` or `livekit`
wheel), `EchoMetrics` (level, ERLE, room floor), `EchoSession` (`session.json` and the WAV
names) and `EchoAnalysis` (the report: echo residuals, Parakeet transcripts, `NameGate` and owner
cosine).
