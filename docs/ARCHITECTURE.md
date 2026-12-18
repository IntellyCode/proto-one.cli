# Jarvis architecture

Status: the lean Jarvis on branch `lean`, 2026-11-26. The full design (System 2, workers, the
panel and the show, speaker recognition and people, the maintenance passes, sleep, lessons,
character, places, findings, the wiki reader and vision) lives at the tag
`full-jarvis-2026-11-26`; its architecture document is `git show full-jarvis-2026-11-26:docs/ARCHITECTURE.md`.
Numbers marked `[measured]` were measured on this M1 Pro (32 GB, macOS 26.6.2, Python 3.13);
`[documented]` come from vendor or paper figures; `[estimate]` and `[unmeasured]` are open and
listed in section 8. Choices and their alternatives are recorded in `docs/DECISIONS.md`;
`docs/ai/MAP.md` and its dossiers are the map for a session that continues the work. System 1 is one model as
mind and voice (section 1, 3.8); it acts through the Mac tools (3.29), loaded on demand through
`ToolSearch`, and hands long work to Claude Code subagents. Every voice is the owner's.

---

## 1. Overview

Jarvis is one Python process on the owner's Mac that listens through the microphone and talks.
Every voice it hears is the owner's. Local models handle hearing and speech. Claude, reached
through the Claude Agent SDK under the owner's subscription login, is the only language model
(D-004):

- **System 1** (`src/jarvis/brain/`, role `responder`) is one model as mind and voice: one session
  per conversation holds the history, decides whether the speech is meant for Jarvis, acts
  through its tools, and writes every sentence the room hears. The model is Sonnet and the effort
  `medium` in the shipped config; `claude.roles.responder` and `responder.effort` set both. Quick
  tasks it does itself; longer ones go to Jarvis's own agents through its `agent_*` tools.
- **Sonnet** (`claude.roles.summary`) writes the rolling summary at the 500,000-token handover.

The local, sub-second layer follows every turn: Silero VAD, Smart Turn, the end-of-turn policy, a
backchannel guard and the barge-in detector, whose `ForegroundGate` admits speech over playback
that stands above the room's floor by `audio.foreground_margin_db`. System 1's `jarvis` tools (the
Mac apps, the screen, transcription, `mute`, `reload`, the intentions and the Claude Code session
tools) load on demand through `ToolSearch` when `responder.tool_search` is on. Under `auto`, the
arbitrary-action, send, delete, call and click tools reach Claude Code's classifier and the rest
are pre-approved; mail, WhatsApp and Safari sends stage with their full read-back in the tool
result and run on the owner's next yes, and every other tool runs at once (3.29). A finished Claude Code session reaches System 1 as an interjection when the floor is free.

Every prompt follows one paradigm (`config/prompts/paradigm.md`, section 3.21): lines of the shape
`[tag]: text`, the owner's speech named by his label, and signal tags for what the parts of Jarvis
tell each other. Model output reaches the speaker whole, and every cap on model input or output is
a runaway guard. Jarvis's character is the constitution in the preset `config/presets/<preset>.md` (D-044, D-548);
its knowledge of its own body comes from config. A lexicon of shared terms corrects the
speech-to-text output and the wake word.

State lives in one SQLite file under `data/`; `TurnLog` keeps every turn. The folder at
`paths.wiki_dir` is the root Jarvis reads anywhere in: Claude reaches it through `Read`, `Glob` and
`Grep`, bounded by `FolderPolicyHook`, and the Mac tools ask one `ReadCheck` on the same root and
deny list. Under `claude.permissions: auto` System 1 writes in the same root outside
the deny list (D-479).

### 1.1 Component diagram

```mermaid
flowchart LR
  MIC[DuplexAudio<br/>AEC3 audio helper] --> SI[SpeechInput<br/>Silero VAD + Parakeet STT<br/>+ LexiconMatcher, ForegroundGate]
  BUS((EventBus<br/>typed events))
  SI -- VadFrame, SpeechStarted/Stopped,<br/>PartialTranscript, FinalTranscript, VoiceBargeIn --> BUS
  BUS --> TC[TurnController<br/>UtteranceTracker, SpeakerRuns,<br/>BackchannelGuard, ProposalGate, ConversationClock]
  TC -- pieces at each pause, the committed turn --> RS[Responder<br/>System 1: Sonnet medium, one session per<br/>conversation, rolling handover]
  CA[ContextAssembler<br/>CoreLayers, BodyFacts] --> RS
  HN[HearingNotes] --> RS
  RS -- jarvis tools via ToolSearch --> JT[JarvisTools<br/>Mac, screen, transcription, mute,<br/>reload, intentions, sessions]
  JT -- sends --> AG[SendApproval<br/>preview, one-time code]
  RS -- Agent --> SUB[Claude Code subagents]
  RS -. handover summary .-> CS[ConversationSummarizer<br/>Sonnet]
  SE[Sessions bridge] -- SessionFinished --> TC
  RS -- answer sentences --> VO[Voice] --> SO[SpeechOutput<br/>Pocket TTS]
  SO -- PlaybackChanged --> BUS
  TC --> TL[TurnLog, PauseLog<br/>data/jarvis.db]
  BUS --> UI[TerminalUI<br/>brain and transcript views, or line UI]
  UI -- UserTextSubmitted, StopRequested --> BUS
```

### 1.2 One turn, end to end

1. The audio helper delivers microphone blocks with Jarvis's own voice removed by AEC3.
   `SpeechInput` runs Silero on each block, opens an utterance on speech onset and streams chunks
   to Parakeet for partial transcripts.
2. After `turns.start_silence_s` of silence the controller enters `user_paused` and sends System 1
   the words said since the previous pause as one piece (`Responder.listen`, 3.8.3). Every pause
   is written to the `pauses` table.
3. On commit `CommitSequence.voice` closes the utterance on the whole transcript and starts
   `Responder.mind(turn, speech_end_ts)`, which releases the listening reply that carries it.
   `SpeakerRuns` makes the final one run of the owner, and `TurnRecorder` writes the user turn.
4. System 1 receives the turn as paradigm lines: the `[Context]` and `[Hearing]` lines and the
   owner's speech line. It replies `<|nothing|>` when the speech is meant for someone else, calls
   a tool when the turn needs an action, and answers in words on every other turn.
5. `SpeechOutput` synthesises each clause with Pocket TTS and plays it; the assistant
   `TurnRecord` holds the spoken words.
6. A long conversation rolls: at 500,000 tokens a background handover opens a new session seeded
   with a Sonnet summary plus the most recent 128,000 tokens verbatim (D-039). The session
   lives until shutdown or the handover: `Responder` publishes `SessionHandedOver` as each handover
   swaps in its session, `ConversationClock` publishes `ConversationEnded` there and at shutdown,
   and the next touch opens the next conversation.

---

## 2. Process and concurrency model

### 2.1 Units of execution

Jarvis is one OS process. Each Claude SDK client is a child process running the bundled Claude CLI.

| Unit | Kind | Owns | Communicates by |
|---|---|---|---|
| Main thread | asyncio event loop | `EventBus`, `TurnController`, `Responder` and its handovers, `Voice`, `Reflector` and its passes, `WorkerPool` tasks, `MaintenanceRunner` and its passes, `Heartbeat`, `ContextAssembler`, `TerminalUI` (the Textual app runs on this loop), Silero VAD calls, the lexicon matcher | bus events, awaited methods |
| PortAudio input callback | PortAudio thread | 512-sample float32 blocks at 16 kHz | `loop.call_soon_threadsafe` into `SpeechInput`'s block queue |
| `stt` thread | `threading.Thread` | Parakeet model (MLX) | job queue in; results back through `call_soon_threadsafe` and `concurrent.futures.Future` |
| `tts` thread | `ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")` | Pocket TTS model (torch CPU) | clause jobs in; sample chunks into the player lanes |
| PortAudio output callback | PortAudio thread | two lane deques, frame counters | lock-protected deques; progress read by `SpeechOutput` |
| `db` thread | `ThreadPoolExecutor(max_workers=1)` | the one `sqlite3` connection (WAL), the schema migrator at open | `Database.run(fn)` awaitables |
| `loop-watch` thread | `threading.Thread`, daemon | the event-loop watch: wakes every `turns.loop_stall_s / 4` seconds and appends every thread's stack to `data/logs/stalls.log` when the loop's beat stands still past the stall length, one dump per stall | the stall dump and one ERROR line; a resume line at INFO |
| Default executor | `asyncio.to_thread` | CAM++ speaker embeddings (sherpa-onnx, one thread per call), EmbeddingGemma embeddings, wiki page reads | awaited calls |
| Claude CLI children | OS processes | one per `ClaudeSDKClient` | SDK stdio transport |

Startup order (the builders of `app/`, `app/app_lifecycle.py`, `app/startup.py`): `Startup` runs registered load steps,
publishes `SystemStatusChanged(system, phase, detail, took_s)` for each (`waiting`, `loading`,
`ready`, `usage_paused`, `failed`, then `closing` and `closed` at shutdown) and hands each
system's close step to `Shutdown`. Round 1: the database opens with the migration and orphaned
conversations close, and the CAM++ speaker embedder loads on a worker thread (a missing model
file reports `failed` and `People` labels every segment as the owner with band `assumed`).
Round 2: the lexicon starts, the stored voice profiles load and, in voice mode, the VAD model and
Smart Turn load; the controller's subscription and the speaker labelling open and the terminal
renders its first frame. Round 3: Parakeet and Pocket TTS in voice mode, the memory text
embedder, the camera when built, System 1's session and the reflection's listening on the bus
load together while the character seed runs in the background. The microphone, the turn
controller's handling of the bus (a typed line sent while loading waits for it) and the heartbeat
open once System 1 has reported `ready`, `usage_paused` or `failed`. The `Reflector` opens its
Opus session on its first pass. Shutdown (`app/shutdown.py`)
runs the registered close steps in reverse registration order, each publishing `closing` and
`closed` with its duration; a step that raises is logged and publishes `failed`, and the next
step runs. The close steps cover the microphone, speech in progress, the workers (5 s grace),
the mind, an open conversation with the end tier's drain (up to 120 s), the background tasks,
the loop watch, speech output and the database.

Hot reload. Ctrl+R in the terminal UI sets `reload_requested`. `ReloadWatch` waits until the
turn controller is `idle` (the current reply finishes), runs `ReloadPreflight.check` (`uv sync`
when `pyproject.toml` changed, then `import jarvis.cli` in an isolated interpreter) and ends the
run on a pass; a failing check shows `Reload cancelled: <error>` as a system line in the
transcript and the running Jarvis continues. A passing check ends `JarvisApp.run` with exit code
`RELOAD_CODE` (3). Shutdown then saves a `ReloadState` to `data/run/reload.json` and skips the
end of the conversation and its end-tier passes. The state holds the conversation id with its
start and last timestamps, the mind's and the reflection's `HandoverState` (summary, carried lines,
pending lines; the reflection's pending lines are its queued thoughts and its task subscriptions),
the mute state, `PeopleState` (voice tracks, temporary guests, people present),
the requests of queued and running tasks with their core numbers, and the typed-mode flag. The
file is written atomically. The same command line starts again through `os.execve`. The new
process takes the file once and honours it when it is at most an hour old (`reload_store.MAX_AGE_S`):
the orphan close leaves the saved conversation open, `ConversationClock` resumes it, the mind and
the reflection open with their carried history, people, mute, typed mode and core numbers return,
the saved tasks are submitted again from their original requests and the transcript refills from
the conversation's stored turns. An unreadable file starts Jarvis as usual.

### 2.1.1 Helper processes

A helper process is a Python module that Jarvis starts as `sys.executable -m <module>`, feeds one
spec, hears report ready and then events, restarts within a budget when it dies, and ends with
Jarvis. `jarvis.helpers` holds the toolkit; each helper adds only its own work. The hot-key helper
and the audio helper use it.

Wire protocol, one JSON object per line. Jarvis to helper: the spec, once (`wake` in the spec holds
the descriptor of a pipe the helper writes one byte to when it streams). Helper to Jarvis: first
`{"ready": {...}}` or `{"failed": "text"}`, then `{"event": {...}}` and `{"error": "text"}`. The
helper's descriptor 1 points at its stderr after the protocol copy is taken, so library prints
reach the helper's log file.

Lifecycle. `Helper.start` runs one `HelperProcess` and raises `HelperError` when the helper reports
`failed`, exits before ready or misses `READY_S` (10 s). One reader thread (`helper-<name>`) waits
on the helper's stdout and the wake pipe and calls `on_event` and `on_wake`; `on_ready` of a run
precedes that run's first event. An unplanned exit logs ERROR and restarts the helper on the reader
thread; a restart that fails to report ready counts as one more exit; the third exit within 60 s
leaves the helper stopped, logs one ERROR and calls `on_failed`, which reaches the status bar
through `Startup.fail` (any thread; `EventBus.call_soon` schedules the publish on the loop).
`Helper.close` closes the helper's stdin; the helper ends at EOF, and so does a helper whose owner
dies or replaces its image with `os.execv` on Ctrl+R (the pipes are non-inheritable). `close`
returns with no child process and no reader thread left.

Hot keys. `GlobalKeys` runs `Helper("hot-key", "jarvis.hotkeys.hotkey_host", spec)` for the
`interrupt`, `mute` and `transcribe` keys. The spec lists each key's name, Carbon modifiers and virtual key code. The host is `ctypes` and Carbon only
(about 23 MB resident, 80 modules): it registers each key through `RegisterEventHotKey`, reports
`ready(handler=..., keys={name: status})`, writes `event(key=name)` per press and runs
`RunApplicationEventLoop` until stdin ends.

Audio. `DuplexAudio` runs `Helper("audio", "jarvis.audio.audio_helper", spec)` with a wake pipe and
four `SampleRing`s that belong to the main process: the spec names the rings, the devices, the
blocksize, the latency, `echo_cancel` and `noise_suppression`. The helper opens one duplex stream
(`DuplexChild`) and reports `ready(mode="duplex")`; when the devices refuse it, an output and an
input stream (`TwoStreamChild`) and `ready(mode="separate", reason=...)`. Both modes write the same
frame and anomaly records, so the main process has one audio path. The rings outlive a restart:
the new helper attaches the same segments and continues at their positions, so a crash loses at
most the samples in flight, playback resumes from the ring and AEC3 re-adapts (a fresh canceller starts with each helper). A stopped audio
helper reports the `microphone` system failed. The audio helper imports numpy, `soxr`,
`sounddevice` and `livekit.rtc` (about 52 MB peak at import, 60 MB with the canceller built).

### 2.2 The event bus

`EventBus` is in-process and typed. Every event is a frozen pydantic model deriving from `Event`.
Producers on the loop call `publish(event)`; producers on other threads call
`publish_threadsafe(event)`, which schedules `publish` on the loop. A consumer calls
`subscribe(*event_types)` and iterates the returned `Subscription`, an async iterator over a bounded
store of events (default 256). An event class with `lossy` true is telemetry (`VadFrame`,
`PartialTranscript`, `HumanState`, `WorkerStream`); every other event is a control event. At the
bound, a new event replaces the oldest held lossy event, a lossy event meeting a store of control
events drops, and a control event meeting a store of control events is held past the bound; each
case logs one warning per minute per subscription. Delivery order per subscription equals publish order.

The bus carries perception, lifecycle, worker results, UI input and bookkeeping. The hot audio path
uses direct awaited calls inside `TurnController` (`flush()`, `say()`, `stop()`, `respond()`), so a
single owner sequences every action that reaches the speaker.

### 2.5 Barge-in and interrupt path

Echo handling runs in two modes. `SpeechInput` checks `playing()` (bound to
`SpeechOutput.is_playing`) on every 32 ms block and drops the block before VAD while a player lane
is active; the controller's `set_muted(True)` extends the drop for `mute_tail_ms` (300 ms) after the
lane drains. The first dropped block abandons an utterance open at that moment: the committed
utterance is already flushed by then, so an open one began after the commit, and its outcome is
unknown. The controller records such a pause as censored (3.7.3).

`DuplexAudio` runs the speaker and the microphone in the audio helper (2.1.1) on one 24 kHz
duplex stream (`DuplexChild`; shared-memory `SampleRing`s carry the played samples, the 10 ms
frame records and the timing anomalies, and the player's callback runs in the main process up to
`LEAD_S`, 0.1 s, before the speaker plays its samples): each helper callback plays the ring's
block, resamples it and the microphone block to 16 kHz, and passes each 10 ms frame with the
block played in the same callback (a zero reference for a block that holds a cue; a fourth ring carries the cue flags, D-543) through one livekit module (`EchoCanceller`: AEC3 set by
`audio.echo_cancel`, the high-pass filter, noise suppression set by `audio.noise_suppression`
(off), delay estimated by AEC3) held by an `EchoReset`: the live canceller plus a spare built ahead of
time by a daemon thread. An input overflow or underflow, a DAC step or a late callback marks the
live canceller stale; at the first played block of the next reply (non-zero playback after `GAP_S`,
1.5 s, of zeros) the callback assigns the spare, once per reply, and the thread builds the next one.
The helper also logs the stream's input and output latency at open and at each slip. Devices that refuse a shared stream get
separate streams in the same helper (`TwoStreamChild`), aligned by PortAudio's
`outputBufferDacTime` and `inputBufferAdcTime` through a `PlaybackReference`. While a lane plays, `HalfDuplex` calls `SpeechInput.set_echo_listening(True)`, which
runs the cleaned blocks through the ordinary path (VAD, hysteresis, transcriber) with the VAD state cleared, and speech that passes `ForegroundGate` once `audio.barge_in_ms` (300) of speech has accumulated within one second makes `SpeechInput` publish `VoiceBargeIn`
and decide the held utterance at once. The name search serves waking from mute only; with `echo_cancel` off,
the half-duplex path above holds (D-469). Barge-in sources:

- **Key**: an empty Enter in the terminal publishes `StopRequested(source="key")`; the global interrupt key, a Carbon hot key registered by the hot-key helper (2.1.1), publishes `StopRequested(source="hotkey")`.
- **Voice**: `VoiceBargeIn` while a reply speaks stops playback and opens the owner's utterance at the voice's onset.

Speech that starts while Jarvis holds the floor and nothing plays (between two spoken utterances,
say, or while System 1 thinks) goes to `BackchannelGuard` (`turns/backchannel_guard.py`), which
keeps its timing and its latest partial text. Speech that stops within `turns.backchannel_ms`
(800) is complete once `backchannel_settle_ms` (500) have passed since the stop. Complete words,
while the responder generates, steer the reply as an `owner_words` injection holding the owner's
`[Person]` line, and are written as the owner's user turn; System 1 judges them in any language.
A complete sound without words leaves the turn with Jarvis. Speech that runs past
`backchannel_ms`, and complete words the reply takes no steer for, are a voice barge-in, or the
start of an utterance once the reply has ended.

On a confirmed barge-in `TurnController.barge_in()` runs through `Interruption.barge_in`
(`turns/interruption.py`), with a 100 ms target:

1. The pause recorder marks the committed pause taken back, and a voice barge-in opens the new
   utterance.
2. `ReplyRunner.stop()` drops the current reply: `SpeechOutput.stop()` clears both lanes, sets the
   TTS stop event, and returns a `PlaybackCut` (measured stop-to-silence 16 ms, generator end
   54 ms); `Responder.stop(cut)` closes the reply's tool gate and returns; a responder task lets the
   executing tool call answer, interrupts System 1's query, drains its stream (measured 9.5 ms on
   Haiku) and rewinds the session to what happened (D-570), while the turn controller goes on.
3. The controller enters `user_speaking` for a voice barge-in and `idle` for a key barge-in.
4. The cut reply's `CommitSequence` writes the assistant `TurnRecord` with the clipped spoken text,
   `was_interrupted=True` and `interrupted_at_fraction`. The next turn's context carries a
   `[note]` line quoting what the owner heard.

### 2.6 Privacy

Every voice and every typed line is the owner's. While the microphone is muted, everything heard
stays on the machine. A typed line reaches System 1 and the code as `[Typed]: ...`, an input
marker for the keyboard (`ContextAssembler` renders it for a turn of channel `text`). Replies carry
no marker; a typed reply reads as the same words System 1 would speak.

### 2.7 Permission mode

Each Jarvis instance has one root folder and one `claude.permissions` value. `safe`, the shipped
default, opens every session read-only: `setting_sources=[]`, `permission_mode="dontAsk"`, the four
mutating built-ins disallowed. `auto`, set in a local config, opens System 1's session at
`permission_mode="auto"`; it writes in the root outside the deny list. The summary pass stays `safe`. In both modes
`strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `--no-session-persistence` for
every role but System 1's (whose transcript persists, D-492) and `FolderPolicyHook` on every file
tool hold. The Mac tools ask one `ReadCheck` (`sdk/read_check.py`)
on the same root and deny list, so a tool's answer is the file tools' answer.

---

## 3. Component contracts

Conventions: every method that touches I/O is `async` unless marked as running on a thread. Types
refer to the contract models in 3.1. File names follow the one-class-per-file rule;
`src/jarvis/<component>/__init__.py` exports the composing class named in each heading.

### 3.1 Contracts (`jarvis.contracts`)

Pure data and interfaces shared by every component. No behaviour beyond pydantic validation.

#### 3.1.1 Literals (`contracts/literals.py`, type aliases only)

```python
TurnState = Literal["idle", "user_speaking", "user_paused", "user_thinking",
                    "answer_speaking", "interjecting"]
EotMode = Literal["normal", "patient"]
SignalTag = Literal["Person", "Guest", "Typed", "Context", "Said aloud", "Unspoken", "Thinking",
                    "Intent", "Style", "Core", "Index", "Memory", "Task", "Hearing", "Action",
                    "SecondThought", "BackgroundThought", "Reflection", "Tasks", "Worker question",
                    "Last time", "Today", "Briefing ready", "Approval"]
IdentityBand = Literal["known", "tentative", "unknown", "assumed"]
FindingSource = Literal["heartbeat", "thought"]
SystemPhase = Literal["waiting", "loading", "ready", "failed", "usage_paused", "closing", "closed"]
SystemName = str                       # components register their own names
PermissionMode = Literal["safe", "auto"]
Visibility = Literal["private", "shared"]
Speaker = Literal["user", "assistant"]
Channel = Literal["voice", "text"]
EndOfTurnMode = Literal["confident", "gaze_commit", "late_commit", "hold_expired",
                        "text", "proactive", "barge_in", "repair"]
BridgeSource = Literal["clip_bank", "none"]
Gaze = Literal["agent", "screen", "away"]
Activity = Literal["absent", "sitting", "typing", "reading", "on_phone", "leaning_back",
                   "gesturing", "walking_away", "standing"]
Effort = Literal["low", "medium", "high"]
SelfEffort = Literal["medium", "high"]
ModelAlias = Literal["haiku", "sonnet", "opus"]
Role = Literal["responder", "reflect", "worker", "escalation", "sleep_agent", "sleep_light",
               "lessons", "skills", "heartbeat", "verifier", "personality", "probe"]
ThoughtLevel = Literal["second", "background"]
ThoughtFate = Literal["queued", "voiced", "declined", "absorbed", "expired"]
InjectionKind = Literal["task", "second_thought", "heartbeat", "intention", "question", "owner_words"]
TaskStatus = Literal["queued", "running", "done", "failed", "cancelled"]
ProposalSource = Literal["worker", "heartbeat"]
ProposalOutcome = Literal["accepted", "deferred", "refused"]
Lane = Literal["bridge", "answer"]
MemoryKind = Literal["episode", "fact", "preference", "reflection", "lesson", "stance",
                     "procedure", "anticipation", "sleep_log", "gist", "note"]
MemoryAuthor = Literal["sleep_agent", "lessons", "responder"]
TraitFamily = Literal["character", "voice", "taste_ideas", "taste_writing", "humour_finds_funny",
                      "humour_lands", "habit", "relationship", "interest"]
Feeling = Literal["interest", "fascination", "amusement", "satisfaction", "admiration", "warmth",
                  "boredom", "frustration", "confusion", "embarrassment", "unease"]
HumourType = Literal["understatement", "irony_of_convention", "absurd_juxtaposition", "wordplay",
                     "callback", "self_deprecation", "deadpan_number"]
Stage = Literal["observation", "candidate", "principle"]
LexiconState = Literal["known", "active", "retired"]
AliasState = Literal["candidate", "active", "blocked", "retired"]
```

`EndOfTurnMode` keeps its values: a commit from `user_paused` is `confident`, a commit from
`user_thinking` is `hold_expired`, a commit in patient mode is `late_commit`; `gaze_commit` belongs
to the camera stage.

All timestamps are wall-clock `float` seconds since the epoch (`time.time()`); durations carry a unit
suffix (`_ms`, `_s`).

#### 3.1.2 Records (`contracts/records/`)

| File | Model | Fields |
|---|---|---|
| `word.py` | `Word` | `text: str`, `start_ts: float`, `end_ts: float` (the end of the word's last letter token; punctuation tokens join the text only), `confidence: float = 1.0` (the mean confidence of the word's tokens) |
| `token.py` | `Token` | `text: str`, `start_ts: float`, `end_ts: float`, `confidence: float` (Parakeet greedy entropy confidence, 0..1) |
| `correction.py` | `Correction` | `raw_span: str`, `term: str`, `term_id: str`, `alias_id: str \| None`, `method: Literal["alias", "fuzzy"]`, `cost: float`, `start_ts`, `end_ts` |
| `answer_unit.py` | `AnswerUnit` | `text: str` (one complete sentence of System 1's answer, trailing space included) |
| `spoken_clause.py` | `SpokenClause` | `text: str`, `lane: Lane` |
| `signal_line.py` | `SignalLine` | `tag: SignalTag`, `label: str \| None` (the name of a `Person` line, the guest number of a `Guest` line), `text: str` |
| `reply.py` | `Reply` | `text: str`, `humour: list[HumourType]`, `nothing: bool` (the `<\|nothing\|>` reply, whose text is empty) |
| `person.py` | `Person` | `person_id`, `name: str \| None`, `guest_number: int \| None`, `created_ts`, `last_spoken_ts: float \| None` |
| `heard_run.py`, `heard.py` | `HeardRun`, `Heard` | `HeardRun(person_id \| None, display, band, text, start_ts, end_ts)`; `Heard(runs: list[HeardRun])`, the speakers of a committed turn in spoken order |
| `system_status.py` | `SystemStatus` | `system: SystemName`, `status: SystemPhase`, `detail: str \| None`, `took_s: float \| None` |
| `name_hit.py` | `NameHit` | `token: str`, `start_ts`, `end_ts`, `sentence_start_ts`, `keep_start_ts`, `confidence: float` (lowest token confidence of the match) |
| `turn_view.py` | `TurnView` | `state: TurnState` |
| `wiki_page.py` | `WikiPage` | `path: str` (relative to the root folder), `section: str` (the wiki folder the file lies in, or `""` outside every wiki), `level: Literal["concept", "source", "other"]`, `title: str`, `authors: list[str]`, `year: int \| None`, `tags: list[str]`, `links: list[str]`, `sha256: str`, `text: str` (body without front matter) |
| `lexicon_term.py` | `LexiconTerm` | `term_id`, `person_id: str = "owner"`, `term: str` (canonical spelling), `kind: Literal["name", "term", "phrase"]`, `source: Literal["seed", "wiki", "owner_typed", "correction", "cited"]`, `state: LexiconState`, `hits: int`, `created_ts`, `last_seen_ts` |
| `lexicon_alias.py` | `LexiconAlias` | `alias_id`, `term_id`, `person_id: str = "owner"`, `alias: str`, `state: AliasState`, `confidence: float`, `evidence: list[dict]` (each `{turn_id, conversation_id, raw_span, signal, confidence}`), `n_conversations: int`, `hits: int`, `undone: int`, `created_ts`, `accepted_ts`, `retired_ts`, `retired_reason: str \| None` |
| `turn_record.py` | `TurnRecord` | `turn_id`, `conversation_id`, `speaker: Speaker`, `channel: Channel`, `t_start`, `t_end`, `text`, `was_interrupted: bool = False`, `interrupted_at_fraction: float \| None`, `latency_to_first_audio_ms: float \| None`, `stt_mean_confidence: float \| None`, `end_of_turn_mode: EndOfTurnMode \| None`, `bridge_source: BridgeSource \| None`, `bridge_text: str \| None`, `task_id: str \| None`, `user_valence`, `user_arousal`, `affect_conf` (`float \| None`), `injected_ids: list[str] = []`, `created_ts`, `utterance_id: str \| None = None`, `person_id: str \| None = None` (the speaker of a user turn), `addressee_id: str \| None = None` (the person an assistant turn answers), `off_record: bool = False` (a turn spoken off the record, left out of memory, lessons and character), `raw_text: str \| None = None` (the Parakeet text before lexicon correction), `corrections: list[Correction] = []` (stored in `lexicon_events`), `humour_types: list[HumourType] = []` (the responder's tagged humour attempts in an assistant turn, stored in `humour_attempts`) |
| `pause_record.py` | `PauseRecord` | `pause_id`, `conversation_id`, `turn_id: str \| None`, `started_ts`, `ended_ts`, `verdict: Literal["commit", "resume"]`, `end_of_turn_mode: EndOfTurnMode \| None`, `ticks: list[dict]` (the first tick carries the raw tokens), `outcome: Literal["committed", "user_resumed", "committed_then_resumed"]`, `mode: EotMode = "normal"`, `rule_version: str = "fusion-1"` (the controller writes `eot.rule_version`, `eot-3`), `audio_path: str \| None = None`, `censored: bool = False` (the answer played its first sample before the speaker resumed) |
| `memory.py` | `Memory` | `id`, `kind: MemoryKind`, `text`, `attrs: dict`, `importance: float`, `strength: float = 1.0` (the stability in days, the time over which retrievability falls to 0.9), `access_count: int = 0`, `last_accessed_ts` (the time of the last use), `created_ts`, `valid_from: float \| None`, `valid_to: float \| None`, `supersedes_id: str \| None`, `confidence: float = 0.7`, `status: Literal["active", "archived"]`, `source_turn_ids: list[str]`, `scope: str \| None`, `speaker_id: str \| None` (who said what the memory holds), `subject_id: str \| None` (whom it concerns), `visibility: Visibility = "shared"`, `core_rank: int \| None` (the place in the core set, 1 first, None outside it) |
| `injection.py` | `Injection` | `kind: InjectionKind` (`task`, `second_thought`, `heartbeat`, `intention`, `question`, `owner_words`), `lines: list[str]` (rendered signal lines), `source_ref: str` (task id, thought id, heartbeat tick id, or for `owner_words` the id of the owner's user turn the words are written as) |
| `speech_proposal.py` | `SpeechProposal` | `proposal_id`, `source: ProposalSource`, `source_ref: str` (task id or heartbeat tick id; the delivery ledger key), `priority: Literal[1, 2, 3]`, `injection: Injection`, `evidence_ids: list[str]`, `created_ts`, `expires_ts` |
| `spoken_result.py` | `SpokenResult` | `utterance_id`, `text_spoken: str`, `first_audio_ts: float \| None`, `finished_ts`, `was_stopped: bool`, `cut: PlaybackCut \| None` |
| `playback_cut.py` | `PlaybackCut` | `utterance_id`, `clause_index: int`, `clause_text`, `fraction_played: float`, `spoken_prefix: str` (all fully played clauses plus the played words of the cut clause), `unsealed: bool = False` (true when the cut clause still waited for its final marker); `words_heard(fraction, total, unsealed)` gives the sealed share as `round(fraction * total)` words and the unsealed share as the floor of `fraction * total`, at most `total - 1` |
| `intention.py` | `Intention` | `intention_id`, `kind: Literal["say", "check", "night"] = "say"`, `text`, `trigger: Literal["clock", "cue", "both", "night"]`, `due_ts: float \| None`, `cue: str \| None`, the status, `created_ts`, `done_ts`, `turn_id` and `task_id` (the worker task that answers a night question) |
| `sdk_run_record.py` | `SdkRunRecord` | `run_id`, `role: Role`, `model: str`, `effort: Effort`, `job_id: str`, `started_ts`, `finished_ts`, `num_turns: int`, `cost_usd: float \| None`, `stop_reason: str \| None`, `is_error: bool` |
| `conversation_record.py` | `ConversationRecord` | `conversation_id`, `started_ts`, `ended_ts: float \| None`, `n_turns: int`, `ingested_ts: float \| None`, `captured_ts: float \| None` |

#### 3.1.3 Events (`contracts/events/`)

Every event subclasses `Event(BaseModel, frozen=True)` with `ts: float`.

| File | Event | Extra fields | Producer -> consumers |
|---|---|---|---|
| `vad_frame.py` | `VadFrame` | `prob: float`, `rms: float`, `muted: bool` | SpeechInput -> TurnController, JarvisTui |
| `speech_started.py` | `SpeechStarted` | `utterance_id`, `onset_ts` | SpeechInput -> TurnController |
| `speech_stopped.py` | `SpeechStopped` | `utterance_id`, `offset_ts` | SpeechInput -> TurnController |
| `partial_transcript.py` | `PartialTranscript` | `utterance_id`, `text` (raw), `words: list[Word]`, `tokens: list[Token] = []` | SpeechInput -> TurnController, JarvisTui, LineUI |
| `final_transcript.py` | `FinalTranscript` | `utterance_id`, `text` (lexicon-corrected), `raw_text`, `words`, `tokens: list[Token]`, `corrections: list[Correction]`, `t_start`, `t_end`, `mean_confidence: float \| None` (mean token confidence) | SpeechInput (returned by `flush()` and published) -> HearingNotes |
| `turn_state_changed.py` | `TurnStateChanged` | `old: TurnState`, `new: TurnState` | TurnStateMachine -> JarvisTui |
| `turn_recorded.py` | `TurnRecorded` | `record: TurnRecord` | TurnRecorder -> JarvisTui, LineUI, MaintenanceRunner, TurnSignalDetector, ReflectionLoop |
| `exchange_recorded.py` | `ExchangeRecorded` | `conversation_id`, `turn_id`, `lines: list[str]` | Exchange |
| `tool_called.py` | `ToolCalled` | `call_id`, `name`, `args` | Responder -> JarvisTui |
| `tool_answered.py` | `ToolAnswered` | `call_id`, `result`, `failed` | Responder -> JarvisTui |
| `user_text_submitted.py` | `UserTextSubmitted` | `text` | JarvisTui, LineUI -> TurnController |
| `stop_requested.py` | `StopRequested` | `source: Literal["key"]` | JarvisTui, LineUI -> TurnController |
| `listening_changed.py` | `ListeningChanged` | `muted: bool`, `reason: ListenReason` (`idle`, `said_for_else`, `owner`, `name`) | Listening -> JarvisTui |
| `name_heard.py` | `NameHeard` | `utterance_id`, `hit: NameHit` | SpeechInput -> Listening |
| `proposal_resolved.py` | `ProposalResolved` | `proposal_id`, `source_ref`, `outcome: ProposalOutcome \| Literal["expired", "delivered"]` | ProposalQueue -> MemoryStore, JarvisTui |
| `conversation_started.py` | `ConversationStarted` | `conversation_id` | ConversationClock -> Heartbeat, JarvisTui |
| `conversation_ended.py` | `ConversationEnded` | `conversation_id`, `started_ts`, `ended_ts`, `n_turns` | ConversationClock -> Responder, Reflector, Heartbeat, MaintenanceRunner |
| `session_handed_over.py` | `SessionHandedOver` | (`ts` only) | Responder -> ConversationClock |
| `sdk_run_recorded.py` | `SdkRunRecorded` | `record: SdkRunRecord` | SdkSession -> JarvisTui |
| `speech_segment.py` | `SpeechSegment` | `utterance_id`, `segment_id`, `start_ts`, `end_ts`, `samples: np.ndarray` (16 kHz float32) | SpeechInput, MutedNameSearch -> SpeakerLabeller |
| `playback_changed.py` | `PlaybackChanged` | `playing: bool`, `utterance_id: str \| None` | AudioPlayer, TextSpeechOutput -> JarvisTui |
| `system_status_changed.py` | `SystemStatusChanged` | `status: SystemStatus` | Startup, Shutdown -> JarvisTui |

#### 3.1.4 Ports (`contracts/ports/`, `typing.Protocol` classes)

Ports let wave-3 packages build against each other with fakes.

```python
class SpeechInputPort(Protocol):
    async def load(self) -> None: ...                              # Parakeet and the VAD model
    def open(self) -> None: ...                                    # the microphone
    def set_muted(self, muted: bool) -> None: ...
    def set_echo_listening(self, active: bool) -> None: ...       # playback guarded by echo cancellation
    def recent_audio(self, seconds: float) -> np.ndarray: ...      # 16 kHz float32, current utterance
    async def flush(self) -> FinalTranscript: ...                  # closes the current utterance
    def abandon(self) -> None: ...                                 # drops the current utterance

class SpeechOutputPort(Protocol):
    async def say(self, clauses: AsyncIterator[SpokenClause], utterance_id: str) -> SpokenResult: ...
    async def play_clip(self, name: str, utterance_id: str) -> SpokenResult: ...
    def stop(self) -> PlaybackCut | None: ...   # the cut of the utterance being spoken; None when it played every clause and its feed ended, or before its first sample
    def is_playing(self) -> bool: ...            # samples reach the device now: echo guards, half-duplex, the voice glyph
    def speaking(self) -> bool: ...              # an utterance is open, from say() until its result, its error or its cancel: every "is Jarvis speaking" decision
    def audio_started(self) -> bool: ...         # the open utterance has played its first sample: the pause censor
    def current_clause_text(self) -> str | None: ...
    def current_clause_progress(self) -> tuple[str, float] | None: ...  # playing clause and fraction

class FaceSourcePort(Protocol):
    def window(self, ms: int) -> list[FaceFrame]: ...
    def latest_state(self) -> HumanState | None: ...

class ResponderPort(Protocol):
    def listen(self, heard: Heard, utterance_id: str, audio_end_ts: float) -> Future[Reply]: ...  # sends or queues one piece
    async def stop(self, cut: PlaybackCut | None = None) -> None: ...  # a barge-in stops the reply and rewinds the session
    def mind(self, turn: TurnRecord) -> AsyncIterator[AnswerUnit]: ...
    def inject(self, injection: Injection, conversation_id: str) -> AsyncIterator[AnswerUnit]: ...
    async def steer(self, injection: Injection) -> bool: ...    # interrupts and answers as the next query
    def heard_last(self, text: str) -> None: ...                # what played of the latest finished query
    async def interrupt(self) -> None: ...
    @property
    def generating(self) -> bool: ...
    @property
    def voice(self) -> ClauseSpeakerPort: ...
    @property
    def last_humour_types(self) -> list[HumourType]: ...
    # CommitSequence also reads Responder.last_injected_ids, declared on the class


class TaskPort(Protocol):
    async def submit(self, request: TaskRequest) -> WorkerTaskRecord: ...
    def running(self) -> list[WorkerTaskRecord]: ...
    async def cancel(self, task_id: str) -> bool: ...

class ProposalPort(Protocol):
    async def propose_speech(self, proposal: SpeechProposal) -> ProposalOutcome: ...

class ListeningPort(Protocol):
    @property
    def muted(self) -> bool: ...
    def request_mute(self, reason: ListenReason) -> None: ...   # closes at the assistant turn ending the reply
    def set_owner_muted(self, muted: bool) -> None: ...         # the owner's M key

class SpeakerEmbedderPort(Protocol):
    def embed(self, samples: np.ndarray) -> np.ndarray: ...     # 16 kHz float32 -> unit vector

class PeoplePort(Protocol):
    @property
    def roster(self) -> list[Person]: ...                        # the people present
    async def introduce(self, name: str, label: str | None = None) -> Person: ...   # creates a person, or names a temporary guest or an unnamed person
    async def correct_speaker(self, said_by: str, turns: list[TurnRecord]) -> int | None: ...   # moves turns and clips to an existing person
    async def forget_person(self, name: str) -> bool: ...        # deletes the person and their voice profile
    def labels(self, utterance_id: str) -> list[SpeakerLabel]: ...

class ClauseSpeakerPort(Protocol):
    async def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]: ...
    @property
    def last_humour_types(self) -> list[HumourType]: ...

class ThoughtPort(Protocol):
    def take(self, conversation_id: str) -> list[Thought]: ...   # every queued thought, oldest first
    def take_second(self, thought_id: str) -> Thought | None: ...  # one queued second thought
```

`ListenReason` is `idle`, `said_for_else`, `owner` or `name`. Latency budget: validation of one
event under 50 µs `[estimate]`.

### 3.2 Event bus (`jarvis.bus`, exports `EventBus`)

```python
class EventBus:
    def __init__(self, loop: asyncio.AbstractEventLoop, queue_size: int = 256): ...
    def publish(self, event: Event) -> None: ...             # loop thread only
    def publish_threadsafe(self, event: Event) -> None: ...  # any thread
    def call_soon(self, callback: Callable[..., None], *args: Any) -> None: ...  # any thread
    def subscribe(self, *types: type[Event], queue_size: int | None = None) -> Subscription: ...

class Subscription:                                          # subscription.py
    def put(self, event: Event) -> None: ...                 # lossy events drop first at the bound
    def __aiter__(self) -> AsyncIterator[Event]: ...
    def close(self) -> None: ...
```

Matching is by `isinstance`, so subscribing to `Event` receives everything. Reads: nothing. Writes:
nothing. Latency: publish to delivery under 1 ms on an idle loop.

### 3.3 Configuration (`jarvis.config`, exports `JarvisConfig`)

`JarvisConfig.load(path: Path, override: Path | None = None) -> JarvisConfig` reads
`config/jarvis.yaml` (tracked defaults) and merges the override file into it, mappings key by key.
The CLI passes the file named by `--config` when given, else `config/local.yaml` when it exists:
the owner's file loads by itself, and `--config` names another file in place of it. Every field is
required, so the YAML file is the one source of defaults; every path resolves to an absolute path
against the working directory. One pydantic model per section, one file each (values below are
the YAML defaults):

| Section model | Key fields (defaults) |
|---|---|
| `PathsConfig` | `data_dir="data"`, `models_dir="models"`, `config_dir="config"`, `wiki_dir="~/Documents"` |
| `AccessConfig` | `deny_read` (the per-Mac patterns of D-275: `~/.ssh/**`, `~/.aws/**`, `~/.gnupg/**`, `~/Library/Keychains/**`, `**/.env`, `**/.env.*`, `~/.netrc`, `~/.config/gh/**`, `~/.docker/config.json`, `~/.zshrc`, `~/.bashrc`, `~/.bash_profile`, `~/.zprofile`) |
| `ClaudeConfig` | `config_dir: Path \| None = None` (the CLI's default login when unset), `permissions: Literal["safe", "auto"] = "safe"` (2.7), `request_timeout_s=5`, `request_retries=1`, `roles: dict[Role, ModelAlias]` = responder haiku, reflect opus, worker opus, escalation opus, sleep_agent sonnet, sleep_light sonnet, lessons sonnet, heartbeat sonnet, verifier haiku, personality sonnet, probe haiku |
| `AudioConfig` | `input_device=None`, `vad_start=0.7`, `vad_stop=0.5`, `pre_roll_ms=300`, `stt_engine="parakeet"`, `stt_chunk_s=0.5`, `stt_context=(256, 256)`, `final_window_s=30.0`, `final_overlap_s=2.0`, `partial_tail_words=50`, `mute_tail_ms=300`, `echo_cancel=True`, `noise_suppression=False`, `barge_in_ms=300`, `unsure_confidence=0.5` (the `[hearing]` threshold) |
| `ListenConfig` | `idle_s=300`, `name="Jarvis"` (the assistant's name, read by the wake word and placed in every prompt's `{name}`), `name_confidence=0.5`, `sentence_gap_ms=400`, `wake_preroll_ms=300`, `wake_window_s=20.0`, `wake_back_s=10.0` |
| `TtsConfig` | `engine="pocket"` (`pocket` or `qwen`), `voice="stuart_bell"` (a name in Pocket TTS's own voice set), `output_device=None`, `blocksize=480` (at least 48, the samples of one clip-edge fade), `frames_after_eos=2` (trailing frames at 12.5 per second after end of speech, per clause), `pocket_volume_db=+12` and `qwen_volume_db=0` (signed decibels of gain on every sample of each engine before playback), `voices_dir="config/voices"` (each voice `<name>.wav`, `<name>.txt` and `<name>.md`), and the Qwen keys `qwen_model` (the model folder), `qwen_voice="jarvis"` (the voice the Qwen engine clones from `voices_dir`), `qwen_streaming_interval_s=0.32` (audio seconds per streamed chunk) and `qwen_lead_ms=300` (the audio a Qwen clause buffers before it plays and again after it runs dry) |
| `TurnsConfig` | `start_silence_s=0.4` (the silence after which System 1 starts its reply), `silent_close_s=8.0` (the silence that closes an utterance after a reply of nothing), `tick_ms=100`; `commit_fast_ms=250`, `commit_late_ms=800`, `hold_expire_ms=2500`, `p_audio_threshold=0.5`, `jaw_open_quiet=0.1` parameterise the `FusionRule`; `backchannel_ms=800`, `backchannel_settle_ms=500` time `BackchannelGuard`; `step_wait_s=60.0` bounds the wait of an interrupt for an executing tool call of a committed reply |
| `ResponderConfig` | `effort="medium"`, `connection_line` (two short lines), `thinking="adaptive"`, `warm_at_start=True`, `context_budget_tokens=1730`, `carry_verbatim=128000`, `handover_at=500000`, `force_at=800000`, `context_window=1000000` (validated in that order), `summary_budget_usd=20.0` |
| `AutomationConfig` | `chrome=False`, `chrome_bundle="com.google.Chrome"`, `chrome_ready_s=20.0`, `calendar=False`, `eventkit_timeout_s=10.0`, `mail=False`, `mail_model="haiku"`, `mail_timeout_s=480.0`, `mail_guard=40000`, `music=False`, `spotify=False`, `osa_timeout_s=15.0`, `library_timeout_s=60.0`, `poll_s=0.25`, `approval_s=600.0` (3.29) |
| `MemoryConfig` | `embed_model="mlx-community/embeddinggemma-300m-bf16"`, `recall_k=8`, `recall_budget_tokens=900`, `recall_guard_items=450` (runaway guard on the tier-2 injections of one session), `core_budget_tokens=25000` (the size of tier 1), `past_min_cosine=0.68` (the relevance floor), `initial_stability_days=14.0` (FSRS's first stability for a Good rating; a new fact stays in the core this long), `stability_guard_days=36500.0` (the runaway guard on stability, FSRS's maximum interval), `core_min_retrievability=0.9` (a fact stays in the core while recalled at FSRS's target retention), `archive_below_retrievability=0.5` (a fact or episode archives once more likely forgotten than recalled), `gist_min_cosine=0.70`, `gists_per_turn=2`, `gist_budget_tokens=450`, `gist_margin=0.05`, `concept_gist_cap=40`, `work_gist_cap=160`, `gists_per_light_pass=3`, `pages_per_task=3`, `review_days=[1, 3, 9, 27, 81]`, `source_weight` (`owner` and `conversation` 1.0, `heartbeat`, `worker` and `reflection` 0.7), `injection_scan: InjectionScanConfig` (`enabled`, `untrusted_sources`, and the `patterns` of each category) |
| `LexiconConfig` | `enabled=True`, `seed="config/lexicon.yaml"`, `max_window=3`, `min_chars=4`, `threshold=0.30`, `common_threshold=0.12`, `max_spelling=0.50`, `margin=0.04`, `w_spell=0.55`, `w_sound=0.45`, `same_first_sound=True`, `max_active=200`, `accept_conversations=2`, `accept_confidence=0.7`, `retire_undos=2`, `alias_max_words=3`, `alias_min_letters=3`, `alias_max_distance=0.65`, `terms_line_tokens=60`, `curate_budget_usd=0.50` |
| `BudgetConfig` | `daily_usd: dict[Role, float]` = heartbeat 80, sleep_agent 50, sleep_light 40, lessons 5, verifier 10, personality 20, probe 2, worker 100, escalation 20; the responder is metered without a cap |
| `UsageConfig` | `pause_line_until="You've hit the Claude usage limit, {owner}. I'll start again after {when}."`, `pause_line_unknown="Claude usage is spent, {owner}. I'll keep checking and start again when it returns."`, `probe_min_interval_s=600`, `probe_max_interval_s=3600`, `probe_grace_s=60.0`, `probe_timeout_s=120.0`, `probe_budget_usd=0.01` |
| `UiConfig` | `show_partials=True`, `status_line=True`, `mode="plate"` (`plate` or `lines`), `fps=15` (1 to 15), `color_system="auto"` (`auto`, `truecolor` or `256`) |
| `TimeConfig` | `timezone: str \| None = None` (system local zone when unset) |
| `LoggingConfig` | `debug: bool` (`false` shipped), `keep_days`, `max_total_mb`, `file_mb`, `heartbeat_min`; `data/logs/jarvis.log` holds INFO and above, with ids, counts, states and timings, and `debug: true` adds `data/logs/debug.log`, which holds every DEBUG line: numbers, decisions, ids and timings, with the STT text the one body it carries |

Every `*_budget_usd` key and every `budget.daily_usd` entry is a runaway guard, sized at ten
times or more the measured cost of a normal session and twenty times or more a normal day
(D-040); `tests/config/test_jarvis_config.py` checks each against its measured basis.
`RepeatBreakerHook` denies the third identical tool call, and each worker session carries the
dollar guard of its effort (D-110).

### 3.4 Audio input (`jarvis.audio`, exports `SpeechInput`)

Responsibility: microphone capture, VAD, utterance segmentation, streaming and final STT.

```python
class MicStream:                       # mic_stream.py; sounddevice.InputStream 16 kHz mono float32, blocksize 512
    def __init__(self, device: str | int | None, on_block: Callable[[np.ndarray, float], None]): ...
    def start(self) -> None: ...
    def stop(self) -> None: ...

class VadModel:                        # vad_model.py; silero-vad ONNX, intra/inter-op threads 1
    def probability(self, block: np.ndarray) -> float: ...
    def reset(self) -> None: ...

class VadHysteresis:                   # vad_hysteresis.py; pure state machine
    def update(self, prob: float, ts: float) -> Literal["start", "stop"] | None: ...
    # start after 2 consecutive frames >= vad_start; stop after 2 consecutive frames < vad_stop

class UtteranceBuffer:                 # utterance_buffer.py; pre-roll ring plus utterance audio
    def push(self, block: np.ndarray, ts: float) -> None: ...
    def begin(self, utterance_id: str) -> None: ...
    def audio(self, seconds: float | None = None) -> np.ndarray: ...
    def clear(self) -> None: ...

class StreamingTranscriber:            # streaming_transcriber.py; owns the stt thread and the Parakeet model
    def __init__(self, model_dir: Path, chunk_s: float, context: tuple[int, int],
                 window_s: float = 30.0, overlap_s: float = 2.0): ...
    def start(self, on_partial: Callable[[str, list[Word], list[Token], float], None]) -> None: ...  # partial, words, tokens, covered audio end
    def begin(self, utterance_id: str, start_ts: float) -> None: ...
    def feed(self, audio: np.ndarray) -> None: ...                        # sends whole 0.5 s chunks, holds the remainder
    def batch(self, audio: np.ndarray, start_ts: float,
              silences: Sequence[tuple[float, float]] = ()) -> Future[list[Token]]: ...
    def finish(self, audio: np.ndarray,
               silences: Sequence[tuple[float, float]] = ()) -> Future[FinalTranscript]: ...  # windowed pass over the utterance
    def abandon(self) -> None: ...
    def stop(self) -> None: ...

class WindowedPass:                    # windowed_pass.py; long audio in consecutive windows joined on the utterance clock
    def __init__(self, model: BaseParakeet, sample_rate: int, window_s: float, overlap_s: float): ...
    def run(self, audio: np.ndarray, start_ts: float,
            silences: Sequence[tuple[float, float]] = ()) -> tuple[str, list[Word], list[Token]]: ...

class SpeechInput:                     # speech_input.py; implements SpeechInputPort
    def __init__(self, config: AudioConfig, models_dir: Path, bus: EventBus,
                 lexicon: LexiconMatcher, playing: Callable[[], bool]): ...
    async def load(self) -> None: ...      # Parakeet on the stt thread; the VAD model loads with the instance
    def open(self) -> None: ...            # the microphone
    async def stop(self) -> None: ...
```

`words.py` holds pure functions: `words_from_tokens` joins Parakeet sub-word tokens into `Word`s (a
letter token starting with a space starts a word; punctuation and whitespace-only tokens join the
current word, and a punctuation token never opens a word, since Parakeet stamps sentence
punctuation at the next speech onset; the word carries the mean confidence of its tokens and an
`end_ts` at its last letter token), and `tokens_from_aligned` keeps every token with wall-clock
times and its confidence.

Behaviour: each block is checked against `playing()` and the mute flag, then pushed to the
utterance buffer, scored by VAD on the loop, and published as `VadFrame`. The first block dropped
by the gate abandons an open utterance (2.5). A hysteresis `start` opens an utterance (with 300 ms
pre-roll) and publishes `SpeechStarted`; `stop` publishes `SpeechStopped` and leaves the utterance
open, so a resumed sentence continues the same utterance. Partials, raw and with tokens, are
published every 0.5 s of audio. `flush()` runs the windowed pass over the utterance's audio with
its recorded silences, cancels any queued partial job, applies `LexiconMatcher.correct` on the
loop (3.18.2), publishes the corrected `FinalTranscript` and resets the stream. Fillers (um, uh,
er) survive the pass as words and the matcher leaves them untouched, so the end-of-turn features
and the transcript keep them. `mean_confidence` is the mean token confidence.

Long speech goes through `WindowedPass` (`speech/windowed_pass.py`). A window ends at the end of
the longest recorded silence that overlaps its second half; when no silence overlaps that half,
the window runs to `audio.final_window_s` and the next window starts `audio.final_overlap_s`
earlier. The join keeps the earlier window's copy of a word the later window repeats, and
`mx.clear_cache()` runs between windows. Audio that ends in a non-speech stretch is trimmed to
0.25 s of that stretch before the pass. `audio.final_window_s` is 30 s and
`audio.final_overlap_s` is 2 s. A final pass peaks at about 2.6 GB including the 1.24 GB
resident Parakeet model (2573 MB at 30, 300 and 600 s); the windowed pass over 600 s takes
11.91 s (`research/notes/r7_hearing_measure.md`), and step 4's bounds read as the cost above
the loaded model. The silences are the VAD stretches of at least 200 ms that `SpeechInput` and
`MutedNameSearch` keep for the open utterance and clear with it.

At each VAD stop edge `SpeechInput` publishes `SpeechSegment` (utterance id, segment id, the
segment's wall-clock span and its 16 kHz float32 samples, kept by `UtteranceBuffer`), which
`SpeakerLabeller` consumes (3.22). `MutedNameSearch` publishes the segment that carries a wake
too.

The comma wake. While the owner's listening gate is closed, `MutedNameSearch` keeps a retained
window of the microphone, streams each VAD segment to Parakeet and hands every partial to
`NameGate`. `NameGate` finds the configured `listen.name` (one- or two-word windows corrected by
`LexiconMatcher.correct_words`) and wakes only when the punctuation around the name addresses it:
a comma directly after it ("Jarvis, ..."), a comma directly before it ("..., Jarvis"), or the
name as a whole sentence with its own sentence mark ("Jarvis?", "Jarvis!", "Jarvis."); a window
whose every token confidence is at least `listen.name_confidence` qualifies. The rule reads
punctuation only, so it is the same in every language and holds no word list. A hit keeps the
sentence carrying the name (its start is the first word after a sentence mark or after
`sentence_gap_ms` of silence, at most `wake_back_s` back, plus `wake_preroll_ms` of audio),
reopens the utterance with that audio, publishes `NameHeard` and opens the gate; the sentence
becomes the first turn. While muted, everything heard stays on the machine.

Transcription mode (D-536). The global key `transcribe`, bound through `ui.global_keys` (no key
is bound by default), toggles the mode. The first press closes the listening gate
(`mute_for_transcription`), starts a `Dictation` in `SpeechInput` and shows the badge recording;
`SpeechInput` sends every block that passes the half-duplex gate to the `Dictation`, which streams
it to Parakeet. In each partial the words up to the last `.`, `?` or `!` that another word follows
are the settled part; when it reads the same in two partials in a row and ends within the stream's
timed span, its lexicon-corrected text is committed, the audio up to that word's end is dropped and
the stream starts again there. When the audio since the last commit nears the timed span, the
`Dictation` cuts at the quietest stretch, queues one batch pass over the audio before it and
restarts the stream, so a long pause keeps the recording bounded. The next press (or any opening
of the gate) ends the dictation at once, queueing its last batch pass and releasing the stream, and
finishes in the background: the badge shows the last pass, the committed text, the cut passes and
the last pass join with single spaces, the whole text goes on the clipboard and in with one
Command-V through `TextTyper.paste`, wherever the focus is, and the badge settles and hides unless
a newer recording has started. A cue during a recording leaves the dictation's stream alone. The
`TranscriptionBadge` helper process draws the recording (`jarvis.badge`).

The muted path hears whole sentences. `MutedNameSearch` begins each muted generation on the
retained audio from `listen.preroll_s` (1.0 s) before the VAD onset, so the first syllable
reaches Parakeet. A stop records the segment's offset; a start within `listen.muted_pause_s`
(1.0 s) of that offset continues the same generation, so a pause at a comma keeps one segment
and the comma rule reads "Hey Jarvis, can you...". A pause of `muted_pause_s` closes the
segment with `StreamingTranscriber.flush()`, which pads the pending tail with silence to a full
chunk and queues its partial job. `NameGate` logs one line per match that finds the name: at INFO
`wake decision: name found, before=<mark> after=<mark> woke=<bool>`, at DEBUG `wake words:
<words>`. On the streaming partials `NameGate.match_new` searches from the first token of the
previous search's last word with `listen.wake_back_s` of earlier tokens as context, judges a
name once a word or a punctuation mark follows it, and judges each name window once per
segment; the batch pass at a segment's close judges the whole segment with `match`.

The muted window. A muted segment that reaches `listen.muted_window_s` (120 s) rolls over:
`MutedNameSearch._roll` reads the retained audio from the later of the segment's start and
`UtteranceBuffer.first_ts`, starts a new transcription generation `listen.wake_back_s` before the
roll under the same utterance id, clears the name gate, sends the window's retained audio to one
batch pass and feeds the generation from the new start. The ring keeps `wake_window_s`, and the
clip of the silence bookkeeping follows the new start, so the next window carries the overlap. A
name in the overlap wakes once. `_retained` also stamps the pause path's batch pass from the
oldest retained sample, which is the wall-clock time of the audio the batch covers.

Reads: microphone, `models/parakeet-tdt-0.6b-v3/`. Writes: bus events. Latency `[measured]`: VAD
0.12 ms per block; partial 0.20 to 0.41 s compute per 0.5 s chunk; final 0.20 s for 5 s of speech,
0.39 s for 13.5 s; lexicon matcher 0.58 ms median at 13 entries, budget 5 ms at 200 active entries.

### 3.5 Speech output (`jarvis.speech`, exports `SpeechOutput`)

Responsibility: audio for the clauses the voice yields, two playback lanes, immediate stop, played
fraction, optional clip bank, and a text-mode stand-in.

```python
class PocketTtsEngine:                 # pocket_tts_engine.py; runs on the tts thread
    def __init__(self, voice: str, frames_after_eos: int | None): ...
    def load(self) -> None: ...
    def synthesize(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]: ...  # 24 kHz float32 chunks

class QwenTtsEngine:                   # qwen_tts_engine.py; runs on the tts thread, tts.engine "qwen"
    def __init__(self, config: TtsConfig): ...
    def load(self) -> None: ...        # the model, the reference clip prepared once, one warm-up pass
    def synthesize(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]: ...  # 24 kHz float32 chunks

class AudioPlayer:                     # audio_player.py; sounddevice.OutputStream 24 kHz, blocksize 480
    def __init__(self, device: str | int | None, blocksize: int, bus: EventBus,
                 loop: asyncio.AbstractEventLoop,
                 stream_factory: Callable[..., Any] = sounddevice.OutputStream,
                 *, lead: int): ...   # the lead in samples
    def label(self, clause_id: str, text: str) -> None: ...
    def enqueue(self, lane: Lane, clause_id: str, utterance_id: str,
                samples: np.ndarray, final: bool) -> None: ...
    def stop(self) -> dict[str, ClauseState]: ...   # empties both lanes; the states of that instant
    def starved(self) -> set[str]: ...              # clauses that ran dry and wait for audio
    def states(self) -> dict[str, ClauseState]: ... # per clause: fraction, sealed, finished
    def begin_utterance(self, utterance_id: str) -> None: ...   # no idle edge between its clauses
    def end_utterance(self, utterance_id: str) -> None: ...     # releases it; idle once the lanes drain
    def active(self) -> bool: ...
    def progress(self) -> dict[str, float]: ...     # clause_id -> fraction played, every tracked clause
    def close(self) -> None: ...
    # the callback drains the answer lane, switching at clause boundaries

class ClauseState(NamedTuple):         # clause_state.py; what the player reports about one clause
    fraction: float                    # share played
    sealed: bool                       # its final marker arrived
    finished: bool                     # its marker played, or it is sealed and every received sample played

def utterance_cut(utterance_id: str, texts: list[str], states: list[ClauseState],
                  fed: bool) -> PlaybackCut | None: ...  # utterance_cut.py; the one rule of SpeechOutput.stop

class TextSpeechOutput:                # text_speech_output.py; SpeechOutputPort for --text mode
    def __init__(self, write: Callable[[str], None], config: TtsConfig): ...

class SpeechOutput:                    # speech_output.py; implements SpeechOutputPort
    def __init__(self, config: TtsConfig): ...
    async def start(self) -> None: ...
    async def close(self) -> None: ...
```

`ENGINES` maps `pocket` and `qwen` to the two engine constructors, and `SYSTEMS` maps them to the
startup system names `pocket_tts` and `qwen_tts`; `SpeechOutput` builds the engine `tts.engine`
names, and the app registers `SYSTEMS[config.tts.engine]` as a startup step.

`say()` consumes `SpokenClause`s, sends each clause to the tts thread on its lane, and returns when
every clause has played or `stop()` cut it; an engine error, a feed error or a cancel stops the
audio, closes the utterance and propagates. `first_audio_ts` is the time the first non-silent
block reached the callback. Every chunk of the active engine is scaled by its volume and clipped to
[-1, 1] on the tts thread before it enters its lane; progress, cut fractions and the playing edge
read sample counts and non-zero samples, which the gain keeps. `QwenTtsEngine.load` loads
`tts.qwen_model`, prepares the clip `tts.voices_dir/<tts.qwen_voice>.wav` once (mono, at the model's
rate) and speaks one warm-up text, so the reference's encode and the first call's compile run at start; `synthesize`
streams one chunk per `tts.qwen_streaming_interval_s` seconds of audio and ends at the next chunk
once `stop` is set. Pocket TTS has no speed parameter; the pace lever is `frames_after_eos`, the
trailing silence after each clause (2 frames, 160 ms), and the speaking rate of the voice
(`stuart_bell`, 2.23 words/s measured).

`current_clause_progress` returns the text of the clause with a fraction played between 0 and 1,
with that fraction; `current_clause_text` returns the same clause's text alone. The player's
`progress` map holds the played fraction of each tracked clause, at most 1,024; `end_utterance`
releases the utterance, and playback reports idle once its lanes drain. `TextSpeechOutput`
returns None for the progress, since a written clause appears whole; at the one show-or-speak
switch, `SpeechRouter.current_clause_progress` follows the active output.

`ReplyReader` (3.21) reads every reply before it reaches `say()`: it removes markdown and the
humour tags `⟨h:<type>⟩` (3.20.6). Each answer sentence reaches `say()` as its own
`SpokenClause` on the answer lane and plays as Pocket TTS synthesises it.

Playback events. `AudioPlayer` logs the start and end of each clause with its utterance id and
publishes `PlaybackChanged(playing, utterance_id)` through `publish_threadsafe`: `playing=True`
where the first non-zero samples of a playback run reach the device, and `playing=False` once
both lanes and every utterance opened with `begin_utterance` have drained. A synthesis gap
inside an utterance keeps the state at playing. `TextSpeechOutput` publishes the same event for
a written reply. The UI reads SPEAKING from these edges.

Lead, ramps and fractions. A clause starts playing once it holds the larger of `lead` and
`2 * RAMP` samples (`RAMP` is 48, 2 ms), or its final marker; `lead` is `tts.qwen_lead_ms` for
Qwen and 0 for Pocket. The first and last `RAMP` samples of a clause fade across as many chunks as
they span. A playing clause keeps its last `RAMP` samples in reserve; when nothing more is queued
it plays them as a fade-out, waits until it holds the larger of `lead` and `2 * RAMP` samples, or
its final marker, and fades back in. A clause's fraction is its played samples over its received
samples, at most 0.95 until its final marker arrives (D-314).

#### 3.5.1 Spoken units

`Voice.speak` yields one `SpokenClause` per complete answer sentence on the answer lane. The first
clause of a reply carries the latency; every later clause forms while the previous one plays.
`Interjection` speaks a proposal's answer the same way. `SpeechOutput` synthesises each clause as
one job on the tts thread; `AudioPlayer` switches at clause boundaries. Pocket TTS itself splits text over 50 tokens at sentence ends and commas, which
bounds the synthesis chunk of a long clause.

Reads: `models/` Pocket TTS weights, `tts.voice`. Writes: audio device. Latency `[measured]`: first
audio chunk 0.07 to 0.12 s for a 13-word clause; enqueue to callback 13 ms; device latency 55 ms;
stop to silence 16 ms; generator stop 54 ms; RTF 0.25 to 0.32.

### 3.7 Turn-taking and decision gate (`jarvis.turns`, exports `TurnController`)

Responsibility: System 1. Owns the turn state machine, the end-of-turn decision, barge-in, the
proactive-speech gate, conversation boundaries, and the per-turn and per-pause records.
It is the only writer to the audio path.

```python
class SpeakerRuns:                     # speaker_runs.py; joins word times with the segment labels
    def heard(self, final: FinalTranscript) -> Heard: ...       # the committed turn's runs of person and text
    def partial(self, partial: PartialTranscript) -> Heard: ... # the runs of the partial so far
    # `_labels` is one vectorized nearest-label pass; `_text` advances the index by at least one word per correction

class FaceCues: ...                    # face_cues.py; camera stage, kept with the vision code
class FusionRule: ...                  # fusion_rule.py; round-1 rule, kept with the vision code

class ProposalGate:                    # proposal_gate.py; pure rules over GateContext
    def __init__(self, config: HeartbeatConfig): ...
    def evaluate(self, proposal: SpeechProposal, ctx: GateContext) -> ProposalOutcome: ...

class ConversationClock:               # conversation_clock.py
    async def touch(self, now: float) -> str: ...               # returns the open conversation id, opening one if needed
    async def end(self) -> bool: ...                            # ends the open conversation now (shutdown)
    async def run(self) -> None: ...                            # publishes ConversationEnded at each SessionHandedOver
    @property
    def conversation_id(self) -> str | None: ...

class TurnController:                  # turn_controller.py; implements ProposalPort, composes the classes below
    def __init__(self, config: TurnsConfig, audio_config: AudioConfig,
                 heartbeat_config: HeartbeatConfig, bus: EventBus,
                 speech_in: SpeechInputPort | None, speech_out: SpeechOutputPort,
                 faces: FaceSourcePort | None, responder: ResponderPort,
                 turns: TurnLog, pauses: PauseLog, proposals: ProposalStore, clock: ConversationClock,
                 quiet_hours: Callable[[float], bool], now=time.time, sleep=asyncio.sleep,
                 cut_in: bool = False, off_record: Callable[[], bool] = lambda: False): ...
    async def run(self) -> None: ...
    async def submit_text(self, text: str) -> None: ...
    async def barge_in(self, source: Literal["key", "voice"]) -> None: ...
    async def propose_speech(self, proposal: SpeechProposal) -> ProposalOutcome: ...
    @property
    def state(self) -> TurnState: ...
    @property
    def view(self) -> TurnView: ...                             # read by TerminalUI every redraw
```

The baseline's `FusionInputs`, `FusionVerdict`, `FaceSummary`, and `GateContext` (`state`,
`idle_for_s`, `human: HumanState | None`, `now`, `last_proactive_ts`, `quiet_hours: bool`,
`delivered_refs: set[str]`) are pydantic models in `turns/`, one per file.

`TurnController` (253 lines) wires one class per concern, each in its own file:
`TurnStateMachine` (state and `TurnStateChanged`), `UtteranceTracker` (speech onsets, the pause,
the reply started at it and the commit), `PauseRecorder` (the pause record and its label),
`CommitSequence` (the reply to a committed or typed turn, 3.7.5), `ReplyRunner` (the one current
reply, its cut and `cut_at_word`), `TurnRecorder` (one row per user turn and one assistant row per
reply, with `source` and `opener_text`), `Interruption` (resume and barge-in), `BackchannelGuard`, `HalfDuplex` (mute and barge-in
mode), `Interjection` (delivering an accepted proposal) and `ProposalQueue` (the gate's retries,
expiry and delivery ledger). `run()` subscribes to `VadFrame`, `SpeechStarted`, `SpeechStopped`,
`PartialTranscript`, `UserTextSubmitted`, `StopRequested`, `WorkerEvent` and `PresenceRollup`.

#### 3.7.1 States

`idle` -> `user_speaking` on `SpeechStarted`. `user_speaking` -> `user_paused` once
`start_silence_s` passes after the VAD stop: the tracker reads `SpeechInput.transcript()` and
sends System 1 the words since the previous pause as a piece (`Responder.listen`). `user_paused`
-> commit when a speech sentence waits in the reply to the latest piece; -> `user_thinking` when
that reply is `<|nothing|>` or a tool call, the utterance staying open. `user_paused` and
`user_thinking` -> `user_speaking` on `SpeechStarted`; the generation runs on. `user_thinking` ->
commit once a speech sentence waits or the silence reaches `silent_close_s`; a pause whose
transcript holds no words drops the utterance there. Commit -> `answer_speaking` -> `idle` at the
end of the reply. Speech in a speaking state while nothing plays takes the floor at its first
partial with a word; the backchannel guard drops wordless sounds (2.5). After a commit on a
speech sentence, a `SpeechStarted` before the answer's first audio is a resume: the controller
stops the reply (`Responder.stop`, D-570), marks the pause `committed_then_resumed` and enters
`user_speaking`. Any speaking state -> `user_speaking` (voice) or `idle` (key) on barge-in, the reply stopped in both; the key stops System 1's reply in every state. `idle` -> `interjecting` on an accepted proposal -> `idle`. Every change
publishes `TurnStateChanged`.

#### 3.7.2 Pause records

Each pause is written to `pauses` with rule version `start-1`: `user_resumed` when speech resumed
before a commit, `committed_then_resumed` when it resumed after a commit and before the answer
began, and `committed` once the answer's first audio plays or the answer begins without audio.

#### 3.7.5 Commit sequence

`UtteranceTracker` feeds System 1 while the speaker pauses: at each pause it calls
`Responder.listen(heard, utterance_id, audio_end_ts)` with the `Heard` runs of the words said
since the previous piece. A reply that reaches a tool call commits the turn, and the commit lets
the held call run. `CommitSequence.commit(mode, now, speech_end_ts, final, since_ts)` enters
`answer_speaking`, starts `voice()` on the words of `final` after `since_ts` as the current
reply through `ReplyRunner`, and closes the pause as committed. `voice()`
(`turns/commit_sequence.py`):

1. closes the speech input's utterance on the whole transcript and starts the reply from the
   responder's `mind(turn, speech_end_ts)`. The listening reply that carries the turn's
   utterance is released and streams its waiting sentences from the first one; every other turn
   assembles its context through `ContextAssembler.for_turn`. Held items stay in the hold for the
   idle reply.
2. splits the committed `FinalTranscript` with `SpeakerRuns` into the `Heard` runs of
   each speaker and writes one user `TurnRecord` per run with its `person_id` (text, times, mean
   confidence, mode, the latest presence rollup's affect), publishing each. `utterance_id`,
   `raw_text` and `corrections` stay unset on a voice turn; the final's raw text and corrections
   reach `HearingNotes` on the bus. A transcript with an empty text ends the commit: it logs at
   INFO `Nothing heard; no turn committed` and returns with no turn recorded.
3. streams the responder's `AnswerUnit`s into `SpokenReply`, which reads each unit through
   `Voice.speak` into a `SpokenClause` and passes it to `speech_out.say(...)` while the reply is
   current; the mind answers each run as it was read. The reply's end tells the pause recorder
   that the answer ended.
4. writes the assistant `TurnRecord`: the words of every utterance the reply spoke, its audio
   counted in the span and in `latency_to_first_audio_ms` (from the last word end to the first
   audio), the mind's sentences in `raw_text`; `addressee_id` is the person of the run the reply
   answers; `injected_ids` and `humour_types` come from the responder. A reply of `<|nothing|>`
   speaks nothing and writes no assistant turn.

A steer from System 2 reaches `SpokenReply.steer` (3.24): the units that wait are dropped, the
clause that plays finishes, the audio stops at the clause boundary, and the steered reply speaks
as the next utterance of the same reply. The reply runs to its end, and the assistant turn records
`end_of_turn_mode="repair"` when a steered utterance spoke. `SpokenReply` holds its segment of
speech as one named state (`waiting` between utterances, `speaking` once `speak` starts one,
`ending` once its cut is read); a steer in progress and a cut that waits unread each hold across
segments. The units that wait leave through `drop_answer_units` (`turns/answer_queue.py`), the
one drain both halves of the reply share. `SpokenReply.resolve(resolved, turn_id)` reports the
fate of every thought a steer delivered (`voiced` with the turn id when its segment spoke,
`declined` when it ended with `<|nothing|>`, None when the reply stopped first), for the commit
sequence and the interjection alike.

The cut-in. With `reflection.cut_in`, a second thought that arrives while `ReplyRunner.speaking()`
reports an open utterance takes the cut path before the steer path. `ReplyRunner.word_cut()` builds
a `WordCut` over the speech output: `point()` reads `current_clause_progress`, counts each word of
the playing clause as an equal share, and returns the clause with its words up to the next
boundary, or None between clauses; `wait()` polls every `WORD_POLL_S` (0.01 s) until the fraction
reaches the boundary or the clause changes, for at most `WORD_POLLS` (200, a 2 s runaway guard).
While System 1 generates, the steer carries the cut's point and `SpokenReply._cut_at_word` stops the
audio at that boundary inside the reply's own steer, so the steered answer speaks as the reply's
next utterance. With no generation running, the same open-utterance read (`speaking()`) lets
`cut_at_word` stop at the word, in a playing clause, between two clauses and while a clause
synthesises, and the controller delivers the thought with a `[Context]` line from `speech_cut` that
quotes the sentence and `spoken_prefix`, and sets the latest `[Said aloud]` line to what played
through `Responder.heard_last`. A stop the reply makes itself keeps its cut with `was_stopped`
false, and the assistant turn reads `was_interrupted` false with where the cut fell. A written reply
reports its clause as whole and stops at once.

A reply whose stream raises is logged at ERROR and recorded as failed, interrupted, with what it
spoke (`TurnRecorder.reply(..., failed=True)`); a turn that spoke nothing stays silent. A delivery
of a proposal that raises is logged the same way (`turns/interjection.py`). Every reply and
delivery ends by returning the controller to `idle`.

`submit_text()` writes a `channel="text"` user turn with `end_of_turn_mode="text"`, then runs
`CommitSequence.text()` as the reply: the same pipeline as `voice()` on one run of the owner
marked typed (`SpeakerRuns.owner_heard(text, ts, typed=True)`). The assistant turn is recorded
on the text channel with the words shown.

Typed mode. `TypedMode` is one shared flag, `on`. `CommitSequence.text()` sets it when a typed
line arrives and `CommitSequence.voice()` clears it when a spoken turn commits; it is off at
startup. `SpeechRouter.say` (`speech/speech_router.py`, an implementation of `SpeechOutputPort`)
is the one show-or-speak switch: while `on`, the clauses of answers, task results and thoughts go
to `TextSpeechOutput`, which shows each clause in the live area as it arrives and writes the whole
reply to the transcript as one entry through `ui.write`; a spoken turn sends its clauses to
Pocket TTS. An injection (a task result, a second thought, a heartbeat
observation) keeps the mode of the moment. System 1 writes everything in both modes.
`is_playing()` reports audio at
the device, so the microphone stays open while a reply is written, and typing works while the
microphone is muted. The status bar's audio slot reads `typing` where it reads `speaking` in
speech mode (`BrainState.typing`, from the typed flag of the playback event).

#### 3.7.7 Half-duplex

`SpeechInput` drops each block while a lane plays (2.5). `HalfDuplex` sets
`speech_in.set_muted(True)` while the tick sees `speech_out.is_playing()` and for `mute_tail_ms`
after playback ends; the same tick tells the pause recorder whether the open utterance has played
its first sample (`audio_started()`), which decides `censored` (3.7.3). With
`audio.echo_cancel` on it calls `speech_in.set_echo_listening(True)` while a lane plays, and a voice over playback
reaches the controller as `VoiceBargeIn` (D-469).

Three reads serve the speech state. `speaking()` is true from `say()` until its result, its error
or its cancel, and answers every decision whether Jarvis is speaking: the second-thought
cut-in, the word cut's stop and the listening idle deferral. `audio_started()` is true once the
open utterance has played its first sample and answers the pause censor. `is_playing()` is true
while samples reach the device and answers the echo questions: the `SpeechInput` gate,
`HalfDuplex`, the turn controller's speech-start guard and its settle, and the terminal UI's voice
glyph.

#### 3.7.8 Proposal gate

All conditions are evaluated in code on every call and on every retry.

| Source | Accept when | Defer when | Refuse when | Expiry |
|---|---|---|---|---|
| Worker result of System 1 (priority 3) | state `idle` for >= 1 s | any other state; `present == false` | `source_ref` already delivered | 30 min, then shown in the terminal and offered to later turns through `[untold]` when relevant (5.2) |
| Worker failure (priority 2) | state `idle` for >= 1 s | any other state | already delivered | 30 min |
| Heartbeat (priority 1) | state `idle` for >= 3 s, present, outside quiet hours, no proactive speech in the last 90 min | `activity in {typing, on_phone}`; any state other than idle | `present == false`, quiet hours, already delivered | 10 min |

In `--text` mode presence counts as true. `ProposalQueue` stores each proposal in `proposals` once,
when it is proposed, and publishes `ProposalResolved` for every later outcome (deferred,
delivered, expired, refused).

With the camera off, a missing human state counts as present here; a heartbeat proposal reaches the
gate only after the heartbeat's own presence rule admitted its tick (3.15).

Reads: bus, `SpeechInput` transcripts. Writes: `turns`, `pauses`, `proposals`, `conversations`.
Latency: the reply starts `start_silence_s` after the VAD stop and the transcript read, and the
turn commits when the reply is ready; barge-in under 100 ms.

### 3.8 Brain (`jarvis.brain`, exports `Brain`)

Responsibility: System 1, the quick self (D-084). One responder session per conversation with its
rolling handover, its reply started at the pause and adopted at the commit, the `Voice` that reads
each answer sentence into a spoken clause, the per-session, per-turn and per-task context in
paradigm lines, and the custom tools it calls. The memory pass (`Reflector`), its reply parser and
the memory seed live in `jarvis.reflector` (`reflector/reflector.py`, `memory_seed.py`), with the
dossier [reflector](ai/reflector.md); the brain package holds System 1 and what feeds it.

```python
class ContextAssembler:                # context_assembler.py
    def __init__(self, personality: Personality, retriever: Retriever, embedder: Embedder,
                 memories: MemoryRepository, turns: TurnLog, tasks: TaskPort,
                 task_records: TaskStore, faces: FaceSourcePort | None, proposals: ProposalStore,
                 lexicon: Lexicon | None, prompts: PromptLibrary, persons: PersonStore,
                 owner: OwnerName, config: JarvisConfig,
                 listening: ListeningPort | None = None,
                 thoughts: ThoughtPort | None = None,
                 places: Callable[[str], Awaitable[list[str]]] | None = None,
                 day: Callable[[str, float], Awaitable[list[SignalLine]]] | None = None,
                 waiting: Callable[[str, str], Awaitable[list[SignalLine]]] | None = None): ...
    async def for_turn(self, conversation_id: str, text: str, channel: Channel, before: float,
                       exclude: set[str]) -> TurnContext: ...          # 5.2
    async def session_prompt(self, job_id: str, summary: str | None,
                             carried: list[str]) -> SessionPrompt: ...  # 5.1
    async def for_task(self, request: TaskRequest) -> TaskContext: ...  # 5.3
    async def recall_deep(self, query: str, since: str | None, until: str | None) -> str: ...
    async def reflection_blocks(self) -> list[str]: ...                # the [Core] lines of the learned principles
    def speakers(self, turn: TurnRecord, heard: Heard | None, present: list[str]) -> list[str]: ...
    def speech(self, turn: TurnRecord, heard: Heard | None) -> list[str]: ...

class CoreLayers:                      # core_layers.py; the layers every session prompt shares
    def __init__(self, personality: Personality, memories: MemoryRepository,
                 sections: list[str]): ...
    def enclave(self) -> str: ...                                      # the constitution, byte for byte
    async def learned(self, audience: Audience) -> tuple[list[str], list[str]]: ...

class RelevanceFloor:                  # relevance_floor.py; past items enter a turn by relevance only
    def __init__(self, embedder: Embedder, memories: MemoryRepository, min_cosine: float): ...
    async def keep(self, items: list[RecalledItem], current: set[str]) -> list[RecalledItem]: ...

class BodyFacts:                       # body_facts.py; "## My body" and "## Where I live" from config
    def body(self) -> str: ...
    def home(self) -> str: ...

class TaskAdmission:                   # task_admission.py; the folder and write scope of a task
    def __init__(self, root: Path, trusted: list[Path], auto: bool): ...
    def admit(self, cwd: str | None, writes: list[str], owner: bool) -> tuple[str | None, list[str], str | None]: ...

class SendApproval:                    # mac/send_approval.py; the two-step check of the send tools
    def __init__(self, ttl_s: float = CODE_TTL_S, clock: Callable[[], float] = time.monotonic): ...
    async def send(self, tool: str, args: dict[str, Any], preview: str,
                   run: Callable[[], Awaitable[str]]) -> dict[str, Any]: ...

class HearingNotes:                    # hearing_notes.py; follows FinalTranscript on the bus
    async def run(self) -> None: ...
    def annotate(self, context: TurnContext, text: str) -> TurnContext: ...  # adds [Hearing]

class DayLines:                        # day_lines.py; the first-turn lines
    def __init__(self, conversations: ConversationStore, memories: MemoryRepository,
                 tasks: TaskStore, time: TimeSense, owner: OwnerName,
                 intentions: Callable[[], Awaitable[list[Intention]]],
                 briefing: Callable[[float], Awaitable[str | None]]): ...
    async def lines(self, conversation_id: str, now: float) -> list[SignalLine]: ...

class Provenance:                      # provenance.py; the sources behind a belief
    def __init__(self, retriever: Retriever, memories: MemoryRepository, turns: TurnLog,
                 tasks: TaskStore, persons: PersonStore,
                 day_text: Callable[[float], str]): ...
    async def trace(self, claim: str, present: dict[str, IdentityBand],
                    turn_text: str) -> list[str]: ...   # TRACE_K = 10

class MemoryTools:                     # memory_tools.py; System 1's memory tools through `extra`
    def __init__(self, memories: MemoryRepository, retriever: Retriever, turns: TurnLog,
                 persons: PersonStore, embedder: Embedder, provenance: Provenance,
                 off_record: OffRecord, bus: EventBus,
                 conversation: Callable[[], tuple[str | None, str | None]],
                 speakers: SpeakerRuns | None, clock: Callable[[], float] = time.time): ...
    @property
    def tools(self) -> list[SdkMcpTool[Any]]: ...

class TaskOrigin(BaseModel):            # task_origin.py; where a task request comes from
    conversation_id: str | None; origin_turn_id: str | None; requester_turn_id: str | None

class TaskTools:                       # task_tools.py; the task tools both selves serve
    def __init__(self, tasks: TaskPort, admission: TaskAdmission,
                 origin: Callable[[], Awaitable[TaskOrigin]],
                 started_by: Literal["quick", "reflection"], owner_label: str,
                 clock: Callable[[], float] = time.time): ...
    def tools(self) -> list[SdkMcpTool[Any]]: ...
    # start_task, task_result, message_task, cancel_task and relaunch_task, and answer_task
    # for quick; a request with `writes`, a relaunch that widens `writes`, and a message or
    # relaunch to a task that writes, need the owner's turn (D-173, D-243)

class JarvisTools:                     # jarvis_tools.py; create_sdk_mcp_server("jarvis", ...)
    def __init__(self, tasks: TaskPort, context: ContextAssembler,
                 conversation: Callable[[], tuple[str | None, str | None]],
                 frames: Callable[[int], list[tuple[float, np.ndarray]]] | None,
                 memories: MemoryRepository, turns: TurnLog, embedder: Embedder,
                 lexicon: Lexicon | None, job_id: Callable[[], str],
                 on_action: Callable[[str, dict, str], None],
                 listening: ListeningPort | None = None,
                 people: PeoplePort | None = None, *,
                 task_tools: TaskTools, extra: Sequence[SdkMcpTool[Any]] = ()): ...
    def server(self) -> McpSdkServerConfig: ...
    @property
    def names(self) -> list[str]: ...
    # tools: task_tools.tools(), task_status(),
    #        recall_deep(query, since, until), remember(about, hint), mute() with a listening port,
    #        lexicon_correct(heard, meant) with a lexicon, introduce(name, label?),
    #        correct_speaker(said_by, turn, count?, heard_as?) and forget_person(name) with people,
    #        look(n) when frames exist, and the extra tools
    # `on_action` records each tool call and its result in the running exchange

class Sentences:                       # sentences.py; cuts the text deltas into complete sentences
    def feed(self, text: str) -> list[str]: ...
    def flush(self) -> list[str]: ...

class Exchange:                        # exchange.py; the lines of one reply
    def bind(self, conversation_id: str, source_ref: str) -> None: ...
    def end(self) -> None: ...                             # publishes ExchangeRecorded

class Reply:                           # reply.py; one generation of System 1
    def __init__(self, exchange: Exchange, conversation_id: str | None, state: ReplyState,
                 utterance_id: str | None = None, audio_end_ts: float = 0.0): ...
    def piece(self, utterance_id: str | None, audio_end_ts: float) -> None: ...  # clears ready
    def supersede(self) -> bool: ...                       # drops the waiting units; True if speech
    def drop_units(self) -> None: ...                      # drop_answer_units(queue)
    @property
    def speech_waiting(self) -> bool: ...                  # a speech unit waits in the queue
    @property
    def deferred(self) -> bool: ...                        # state != "live": said lines stay out
    # state in listening, live; exchange, utterance_id, audio_end_ts, started_ts, queue,
    # released, thoughts, streaming, task, generating, steers, cut, ready, outcome

class SaidLine:                        # said_line.py; one [Said aloud] line of a query
    def __init__(self, exchange: Exchange, index: int | None, at: int | None, line: str | None): ...
    def set_heard(self, text: str, lines: list[str]) -> None: ...  # replaces the line, or removes it

class ResponderSession:                # responder_session.py; one SdkSession, auto-compaction off
    async def open(self, prompt: SessionPrompt) -> None: ...
    def stream(self, text: str, context: TurnContext) -> AsyncIterator[AnswerUnit]: ...
    async def interrupt(self) -> None: ...
    async def interrupt_after_step(self, wait_s: float) -> None: ...   # open tool calls answer first, then interrupt
    def kept_point(self, played: set[str]) -> tuple[str, str] | None: ...  # the rewind point of a stopped query
    def kept_calls(self, point: tuple[str, str]) -> set[str]: ...      # the tool calls answered up to a point
    async def close(self) -> None: ...
    result: RunResult | None                                          # carries context_tokens

class ConversationSummarizer:          # conversation_summarizer.py; Sonnet, one query per handover
    async def summarize(self, summary: str | None, lines: list[str], job_id: str) -> str: ...

class Responder:                       # responder.py; implements ResponderPort
    def __init__(self, gateway: ClaudeGateway, context: ContextAssembler, tools: JarvisTools,
                 summarizer: ConversationSummarizer, hearing: HearingNotes,
                 config: ResponderConfig, bus: EventBus, cwd: Path, owner: OwnerName,
                 voice: ClauseSpeakerPort, speakers: SpeakerRuns | None = None): ...
    async def start(self) -> SystemPhase: ...         # opens the session for the first conversation
    async def close(self) -> None: ...
    def listen(self, heard: Heard, utterance_id: str, audio_end_ts: float) -> Future: ...
    async def stop(self, cut: PlaybackCut | None = None) -> None: ...
    def mind(self, turn: TurnRecord) -> AsyncIterator[AnswerUnit]: ...
    def inject(self, injection: Injection, conversation_id: str) -> AsyncIterator[AnswerUnit]: ...
    async def steer(self, injection: Injection) -> bool: ...
    def record_action(self, name: str, args: dict[str, Any], result: str) -> None: ...
    @property
    def generating(self) -> bool: ...
    @property
    def origin(self) -> tuple[str | None, str | None]: ...   # conversation and turn being answered
    @property
    def job_id(self) -> str: ...
    @property
    def last_injected_ids(self) -> list[str]: ...
    @property
    def last_humour_types(self) -> list[HumourType]: ...   # tags read from the spoken clauses
    @property
    def context_tokens(self) -> int | None: ...

class RollingHandover:                 # jarvis.sdk.rolling_handover; the rolling context of a session
    def watch(self, tokens: int | None) -> None: ...     # starts a handover at a threshold
    async def now(self) -> bool: ...                     # runs a forced handover; True on a swap
    async def close(self) -> None: ...
    async def wait(self) -> None: ...
    def carried(self) -> list[str]: ...                  # lines within `carry_verbatim`
    # state: lines, summary, session, job_id

class Voice:                           # jarvis.voice; speaks System 1's answer sentences as written
    def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]: ...
    @property
    def last_humour_types(self) -> list[HumourType]: ...

class Brain:                           # brain.py; composes the above
    def __init__(self, config: JarvisConfig, gateway: ClaudeGateway, memory: MemoryStore,
                 tasks: TaskPort, faces: FaceSourcePort | None, frames: ... | None,
                 bus: EventBus, owner: OwnerName, *, lexicon: Lexicon | None = None,
                 listening: ListeningPort | None = None, people: PeoplePort | None = None,
                 speakers: SpeakerRuns | None = None,
                 thoughts: ThoughtPort | None = None): ...
    async def start(self) -> SystemPhase: ...          # hearing notes, then the responder session
    async def close(self) -> None: ...
    def snapshot(self) -> HandoverState: ...
    def restore(self, state: HandoverState) -> None: ...
    # attributes: personality, context, tools, voice, hearing, responder
```

`TurnContext` (`text: str`, `injected_ids: list[str]`), `SessionPrompt` (`path: Path`,
`injected_ids: list[str]`) and `TaskContext` (`system_prompt_path: Path`, `prompt: str`,
`injected_ids: list[str]`) are pydantic models in `brain/`. `Brain` runs System 1's session in
`<data_dir>/run/responder` with `responder.md`, which includes `jarvis.md` and `paradigm.md`.

System 1's memory tools. `MemoryTools` is served through `JarvisTools`'s `extra` hook, beside the
tools of `places`, `intentions`, `night`, `findings`, `CuriosityTools`' `direct_curiosity` and
`pause_reading`, and `SelfTools`' `reload` and `shut_down`; `tools` returns a fresh list per
consumer. `recall_about(person)` returns what memory holds about a person, one `<kind> <id>: <text>`
line each, through `Retriever.about` and the privacy gate. `forget`, `restore_memory`,
`correct_memory`, `unpin` and `off_record` return their result lines; `off_record` marks the asking turn off the record as it switches the span, and
with `earlier` it marks the person's turn before that one and Jarvis's reply to it too (D-244);
`trace(claim)` asks `Provenance` for the sources of a belief, publishes
`TraceShown` and returns the lines. `DayLines.lines` builds the first turn's `[Last time]`,
`[Today]` and `[Briefing ready]` lines from the conversations, the episodes, the open intentions,
the held tasks and the gists read since; `ContextAssembler.for_turn` adds them once per
conversation and adds `FindingShelf.lines`'s `[Background thought]` lines to every turn.

The send approval. `SendApproval` (`mac/send_approval.py`) is the two-step check of the send tools
(`mail_send`, `mail_redirect`, `whatsapp_send`, `whatsapp_send_file`, `safari_submit` and a
`safari_click` that submits a form), shared by Jarvis and the stdio server. A call without
`confirm` answers the full preview (recipient, account, subject, text, attachments) and a one-time
code bound to the tool and exactly that preview, valid `CODE_TTL_S` (600 s); System 1 shows the
preview to the owner and, on his yes, calls the same tool with the same arguments and the code,
which sends and answers the outcome. An unknown, used, expired or mismatched code refuses and is
spent. Codes live in memory.

#### 3.8.1 The `remember` and `lexicon_correct` tools

`remember(about, hint)` marks the current user turn as a request to remember (D-025 as revised by
FIX-REMEMBER; `.claude/memory/feedback-model-the-meaning.md`). `about` is one of `fact`,
`preference`, `correction`, `outcome`, `other`; `hint` is a few words on what the request seems to
concern. While the conversation is off the record, the handler returns a line that says so and
writes no note, and System 1 says the same in a few words. The handler reads the turn through
`TurnLog.get(turn_id)` from `Responder.origin`, embeds its text, and applies one `add` op of kind
`note` as author `responder` with run id the responder job id: text the user turn verbatim,
`attrs {about, hint, quote, turn_id, conversation_id}`,
importance 0.9, confidence 1.0, `source_turn_ids=[turn_id]`. It returns `Marked.` The note is an
intent marker: recall serves it only inside the conversation that recorded it (3.12.2), so the
mind uses it for the rest of that conversation, and the conversation-end ingest resolves it in
context into a memory that names its referent (3.13.1); a `preference` or `correction` marker goes
to the lessons consolidator (3.14).

`lexicon_correct(heard, meant)` records a correction the owner typed ("I said Knightian, not
nation") through `Lexicon.correct_now` (3.18.4): after `AliasGuard` passes it activates the alias
at once and reloads the matcher; a refusal saves the term and returns the reason. Called with a
canonical term as `heard`, it records an undo of the alias that produced it.

#### 3.8.2 System 1 answers a turn

One `ResponderSession` per conversation: role `responder`, the model from `claude.roles`
(Haiku in the shipped config) at `responder.effort` (`medium`) with `responder.thinking`
(`adaptive`), the `jarvis` tools, and `auto_compact=False` (`DISABLE_AUTO_COMPACT=1`). The session
keeps the CLI's defaults for turns and budget. `responder.warm_at_start` sends one minimal query
when the first session opens. The session lives until shutdown or the handover; `ConversationStarted` and
`ConversationEnded` set the conversation id the turns carry, and each handover publishes
`SessionHandedOver`.
Queries run one at a time under an `asyncio.Lock`.

`mind(turn)`:

1. Every committed turn reaches System 1. It assembles the turn's context through
   `ContextAssembler.for_turn`, adds the `[Hearing]` line of `HearingNotes`, and reads the turn as
   paradigm
   lines: the `[Context]` lines of who spoke and who is present with their identity bands, then
   one speech line per speaker's run (`[Person: {owner}]: ...`, `[Guest 1]: ...`), the `[Memory]`,
   `[Task]`, `[Second thought]` and `[Background thought]` lines. The conversation's earlier
   exchanges enter as speech and `[Said aloud]` lines, the full spoken record in spoken order;
   `ContextAssembler` builds each assistant turn's `[Said aloud]` line once per conversation,
   keyed by turn id (D-207), and a turn carries only the lines its session lacks (D-442). Lines exchanged while a handover ran open the prompt as catch-up lines.
2. System 1 answers in one of three ways: an action with its sentence first and a tool call that
   carries it (`remember`, `mute` when the speech belongs elsewhere, `introduce` when a person
   names a voice, `correct_speaker` when a person corrects an attribution, and the rest); an
   answer; or `<|nothing|>` with a `mute` call when the speech belongs elsewhere. A passing
   remark to someone else gets `<|nothing|>` alone. `mute` is the only way Jarvis mutes itself.
3. `mind` yields complete `AnswerUnit`s; `CommitSequence` passes them through `Voice.speak`,
   which reads each one with `ReplyReader` and yields a `SpokenClause`.
4. The reply joins the conversation's lines; a `<|nothing|>` answer joins as nothing. The
   assistant turn keeps the spoken words in `text` and the reply's units in `raw_text`.
5. `last_humour_types` comes from the spoken clauses, and the reported `context_tokens` feed the
   handover (3.8.5).

`inject(injection)` sends a signal message that carries no speech: a finished worker task, a
heartbeat observation or a second thought. Its answer streams as `AnswerUnit`s on the same reply
and speaks as the turn's own words. `steer(injection)` interrupts the running reply, drains it to
its aborted result and sends the injection as the next query; the reply to it streams on the
running `mind()` or `inject()` iterator, and the interrupted query's remaining sentences are
dropped (3.24). `generating` is true while System 1 writes a `live` reply: a
query of the running `Reply` streams and the reply is `live`.

Each generation is one `Reply` (`brain/reply.py`): a turn's reply and an injection's reply start
`live`; a reply to the pieces of an utterance starts `listening` and moves to `live` when `mind`
releases it. The reply holds its exchange, its event
queue, the units a release yielded, the steers that cut it and its `generating` and `cut` marks;
its `deferred` property keeps the said lines of a listening reply out of the conversation's
lines. `Responder` holds three pointers to replies: `_generation` (the listening reply),
`_draining` (the released reply `mind` drains, whose waiting sentences a steer drops through
`drop_units`) and `_running` (the reply whose query streams). Each `[Said aloud]` line a cut query wrote is one `SaidLine` (`brain/said_line.py`)
with its exchange, its index in the exchange's said lines and its position in the
conversation's lines; `heard(text)` sets the oldest one waiting through `set_heard` and releases
its exchange, and `heard_last(text)` sets the latest line.

Each reply publishes `ExchangeRecorded` when System 1's generation ends: the speech and context
lines the turn carried, one `[Action]` line per tool call with its result, and the
`[Said aloud]` text. An `inject()` reply publishes it when it said or did something, under the
injection's `source_ref`. A listening reply's exchange is bound to its conversation and utterance,
carries the lines of every piece it answered, ends once its generation ended and its units were
released or superseded, and publishes when it said or did something; an exchange that published
nothing hands its context lines to the next listening exchange.

Each tool call of System 1's main thread publishes `ToolCalled` (the call id, the name without the
`mcp__jarvis__` prefix, the arguments as JSON) as `ResponderSession` hands it to `on_call`, and
`ToolAnswered` (the call id, the result text with whitespace runs joined, `failed`) as its outcome
reaches `on_outcome`, a cut query's outcomes included. A call still open when its stream ends is
answered `Interrupted` with `failed`. `JarvisTui` draws the block at `ToolCalled` and completes it
at `ToolAnswered`. A tool call of a listening reply holds both events until the reply's verdict:
they publish in order when the reply is released, and drop when the reply is superseded. A tool
call of a live reply or an injection publishes at once.

The prompt is `responder.md`, which includes `jarvis.md` and `paradigm.md` (3.21). It states,
as positive rules, how System 1 thinks and where it routes (reason hard questions out first,
answer easy turns at once, call `remember` at once, answer from `[Memory]` gists as recollection,
route reading work to `start_task` with effort by difficulty), that it speaks as one person in the
first person from "## My body" and "## Where I live", that it takes the speech in front of it as
possibly addressed to Jarvis, steps back when the speech belongs elsewhere (`<|nothing|>` with a
`mute` call for dictation, a call, people talking among themselves or a text read aloud;
`<|nothing|>` alone for a passing remark), reaches deeper memory through `recall_deep`, and
corrects openly when its answer departs from what it said earlier. It owns the
spoken shape too: short sentences of plain words, one idea each, and a short first sentence.

#### 3.8.3 Pieces and the listening reply

At each pause `UtteranceTracker` calls `Responder.listen(heard, utterance_id, audio_end_ts)` with
the words said since the previous piece, found by aligning the words of the new transcript with
the words already sent (a re-transcribed word that moved in time is sent once); a pause with no
new word sends nothing, and words of the latest transcript no piece carried go out as a last piece
before the commit. The responder counts the complete sentences of the owner's speech
(`audio/sentence_count.py` `count_sentences`: runs of `.`, `?` or `!` before whitespace; a dot that
closes a known abbreviation counts zero; a pause inside a sentence counts its words with the
sentence it completes). Every submission is a draft until the words since the anchor, the end of the last kept
submission's turn, reach `turns.unit_sentences` (3) sentences; `Reply.tail` carries that count
(D-540). A draft is cut if it runs, rewound to the anchor by the fork, and its query repeats the
draft's text ahead of the new piece. A kept submission is never rewound. While a kept reply runs,
pieces queue with pending futures, counted on their joined text, and a reply with no unit waiting
writes no speech: a tool call in flight takes a whole unit into the running query through
`ResponderSession.append` (`SdkSession.append`), where it joins its turn as one speech message; the
start of the reply's text (`ResponderSession`'s `on_text`) cuts the reply and sends the queue as one
piece. The queue also goes when the reply ends, at `turns.queue_sentences` (6) queued sentences, at
the playback and at the commit, which sends what still waits before it releases. An appended piece joins the reply's
exchange as speech lines and grows the reply's `sent` text. Each reply to pieces is a `listening` `Reply`: its sentences wait in its
queue, its `ready` and `outcome` describe the latest piece, and every send supersedes the
sentences waiting. The next message System 1 reads opens with a `[Listening]` line after
sentences with speech were superseded, a piece interrupted a generation, or a released reply was
cut.

System 1's session persists its transcript, and an unheard reply leaves it (D-492). `Responder`
reads `SpeechStarted` on its own bus subscription, at the VAD edge, apart from the turn
controller's lock. At an onset over a listening reply that has sent its query, released no unit,
run no tool call and writes or holds speech, while the live session runs no background task,
`SessionFork` opens a fork of the live session rewound to the transcript point at the start of that
reply's query (`resume`, `resume_session_at`, `fork_session=True`), beside the live session. A
piece that supersedes the reply while the fork is open switches the conversation to the fork, closes
the old session, and sends the reply's own query text followed by the piece's speech, with no
`[Listening]` line for that reply. A fork still opening at the piece is discarded and the piece takes
the `[Listening]` path; the reply's release and a query of another kind discard the fork.
A stopped reply keeps the `[Said aloud]` record: its line holds the words that played (D-570).

A tool call of a listening reply runs the moment System 1 makes it, while the owner keeps
speaking or after (D-491). The first call marks the reply ready with outcome `tool`, which
commits the turn. The responder prompt carries the rule for acting: System 1 judges with each
piece whether the instruction is complete, acts once it is, and takes no actions after a request
to hold off until the owner says to go ahead.

`mind(turn, speech_end_ts)` releases the listening reply whose utterance is the turn's: its queued
sentences stream, then the rest as they arrive, so the first complete sentence plays as the turn's
first sound; at the release's end the `[Said aloud]` line holds the released sentences.
`stop(cut)` (a voice barge-in, a resume, the key, addressed typed text) is the one stop of a
committed reply, called the moment the owner's words arrive. It marks the lines `cut` shows as
played and closes the reply's tool gate: every later tool call of the reply is denied. It returns
then; a responder task waits for the executing tool call, up to `turns.step_wait_s` (60 s; the
interrupt then cancels the call), interrupts the reply, and switches the conversation to a fork of
the session resumed at `ResponderSession.kept_point(played)`: the latest of `SdkSession.steps`
(each completed step with the tool calls answered up to it, the prompt echo first) that answered
a call other than `speak` or whose `speak` calls all played in full, the prompt echo when none
qualifies. Every query of the responder waits for the task (`stopped()`). A committed reply that
has not reached its stream is cancelled and sends no query. The speech lines after that point
leave the ledger,
the reply's `[Said aloud]` line holds the words the room heard, and the anchor of the next draft
chain is the point (D-570). A fork that fails to open leaves the session as it is and opens the
next message with `[Listening]`. Every other turn assembles
its context through `ContextAssembler.for_turn`. `MindActivity` reports each change of "a
generation runs" or "a tool call runs".

System 1 holds the nine `agent_*` tools of `Agents` (D-505, D-506) and no `Agent` tool; long work
goes to Jarvis's own agents, which live in Jarvis's process. The responder session holds the
owner's plugin (`skills.owner_plugin_dir`) for its skills and the external servers of
`responder.mcp_servers` beside `jarvis`. `AgentFinished` and `AgentAsked` become `agent`
proposals in the proposal queue, expire after a day and reach System 1 through `inject()` as
`[Agent <name>]` lines; an `[Agent]` line during owner speech waits in the queue or rides with his
next query. At start the app publishes the stored reports and open questions of agents active in
the last seven days, and the delivery ledger refuses the ones System 1 already received. The
rewind's conditions are those of the reply; running agents never block it. `MindActivity.agents`
carries the running agent count. System 1's prompt chooses silence, a spoken result, the `chime`
tool or an answer through `agent_answer`.

#### 3.8.4 Connection trouble and the spoken reply

Every reply passes through `ReplyReader`; code keeps every line System 1 writes. A query that
meets a usage pause ends the reply with the gate's refusal line when nothing has been spoken. A
query that meets a connection, timeout or API failure is logged at WARNING, discards the session
and raises `ConnectionTroubleError`; `CommitSequence` speaks the next `responder.connection_line`
variant, records the user turn and records the assistant turn as failed with the line as its
speech, and the controller returns to `idle`. `connection_trouble` is true from a spoken
connection line until the next completed query. Startup catches a connection failure in the
responder, and the next turn opens a fresh session. Background passes log a connection failure
and retry on their normal schedule.

The voice traits come from the evolving character (3.20.7); no phrase list exists anywhere in the
speaking path.

#### 3.8.5 Rolling context handover

Within one conversation the context rolls (D-039; research/notes/context_growth.md). Every
exchange adds one line per speaker to the conversation's lines. `sdk/rolling_handover.py` owns
the mechanism both long-lived sessions use. When a reply reports `context_tokens` (input plus
cache-read plus cache-creation tokens of its last model call) of at least `handover_at`
(500,000), a background task summarises the lines before the most recent `carry_verbatim`
(128,000) tokens into the rolling summary with `ConversationSummarizer` (role `sleep_agent`,
Sonnet, effort `low`, `handover_summary.md`, cap `responder.summary_budget_usd`), opens the next
session with the summary and the carried lines word for word, runs the caller's priming step, and
swaps it in under the lock between two replies. The responder's session prompt ends in "## This
conversation so far"; its lines exchanged meanwhile open the new session's first prompt.
`ReflectionSession` rolls the same way with its own lines and cap. A reply at `force_at`
(800,000) starts a forced handover that keeps the
previous summary and carries the recent lines without summarising the older ones. A handover
whose source session was replaced or closed closes the session it opened.
`ConversationSummarizer` raises `ValueError` when the run reports an error (`RunResult.is_error`)
or the reply is empty, and keeps any other text as the summary; a failed handover, an unusable summary among its causes, is logged, keeps the live
session, and runs again after a doubling backoff for two further attempts. A normal handover runs
once per session; a forced one runs again on a later reply at or above `force_at`. A session
opened after a usage pause or a connection failure carries the summary and the most recent lines.
A query that ends at a session's budget cap hands over at once and raises `BudgetSpentError`. The
live session is read under the lock, so a handover hands the caller the session the swap
installed.

#### 3.8.6 Context, body and hearing

`ContextAssembler.for_turn` passes the recalled items through `RelevanceFloor`: a turn of an
earlier conversation, an episode or fact none of whose source turns belongs to the current
conversation, and every stance enter the turn only at the cosine its recall search produced of
`memory.past_min_cosine` (0.68) or more; each cosine is logged at DEBUG. `RelevanceFloor.matching(texts, text)`
holds the expired, undelivered proposals (finished worker results and heartbeat remarks that
missed their moment) to the same cosine before they enter `[untold]`. Recall multiplies
`kind_weight` by the memory's `source_weight`; a memory with no source counts as `conversation`,
and `recall_deep` applies no source factor. A new conversation
therefore starts with no summary of the previous one, and the past reaches it only by relevance.
Recall leaves out a memory with `attrs.flagged` and a stance whose evidence names a flagged
memory; `recall_deep` returns them.

`BodyFacts` writes two session-prompt sections from config (D-044, D-114). "## My body": "I think
here, on this computer" at the responder's effort, hearing through Parakeet and speaking with the
Pocket TTS voice `stuart_bell` on this computer, memories found by meaning with
EmbeddingGemma-300M, reading files itself while background tasks write and edit, and the
camera's state. "## Where I live": "My folder is <paths.wiki_dir>. I read anything in it myself,
and my background tasks write in it where I am asked to", then the folder description when set.
Workers receive "## Where I live" too.

`HearingNotes` keeps the latest `FinalTranscript`; a `Word` whose mean token confidence from
`words_from_tokens` is below `audio.unsure_confidence` (0.5) is heard poorly, and `annotate` adds
`[Hearing]: heard poorly: "<word>", ...` to the context of the turn with that text, which
`responder.md` turns into a targeted repair ("you said what about the second chapter?").

Reads: personality, memory, gists, task records, the lexicon's active terms, human state when a
camera runs. Writes: `turns.injected_ids` (through the controller), `note` markers and lexicon
corrections (through the tools), SDK runs (through the gateway), session and task prompt files
under `data/run/`. Latency `[measured]` (WP25 text smoke and fake-voice runs):
first sound 3.38 to 14.84 s after commit in the text harness; the responder's first complete
sentence sets it in that harness.

### 3.9 Personality (`jarvis.personality`, exports `Personality`)

Responsibility: who Jarvis is and what time it is, and the prompt files Claude reads. Read-only over
memory.

```python
class PromptLibrary:                   # prompt_library.py
    def __init__(self, prompts_dir: Path, run_dir: Path, owner: str): ...
    def text(self, name: str) -> str: ...          # the prompt with its includes and {owner} replaced
    def file(self, name: str) -> Path: ...         # writes that text to data/run/prompts/<name>.md

class CoreCharacter:                   # core_character.py; the essay of config/presets/<preset>.md, edited by the owner
    def text(self) -> str: ...
    def sections(self, titles: list[str]) -> str: ...   # named "## " sections with headings, file order
    def section(self, title: str) -> str: ...

class CharacterBlock:                  # character_block.py; the evolving character layer as prompt lines
    async def for_session(self) -> SelfModelBlock: ...                       # "## Who I am now"
    async def for_turn(self, text: str, exclude: set[str], turn_index: int) -> SelfModelBlock: ...

class TimeSense:                       # time_sense.py
    async def block(self, now: float, conversation: ConversationRecord | None) -> str: ...

class SelfModel:                       # self_model.py
    async def for_session(self) -> SelfModelBlock: ...
    async def for_scope(self, tags: list[str], exclude: set[str]) -> SelfModelBlock: ...

class Personality:                     # personality.py; composes CoreCharacter, TimeSense, SelfModel, CharacterBlock
```

`SelfModelBlock` (`text: str`, `ids: list[str]`) is a pydantic model in `personality/`.

`PromptLibrary` assembles each role prompt. A line `{include: <name>}` becomes the text of
`config/prompts/<name>.md`, so a role prompt pulls in the shared files it needs, such as
`jarvis.md` and `paradigm.md`. Every `{owner}` becomes
the label of person `owner` at the call, by plain string replacement, which leaves the JSON
braces of the prompts intact. OWNER NAME (placeholder, written when the owner-name package
lands): the source of that label and the code strings that name the owner. Prompts read as text
and prompts passed to the CLI as system prompt files both go through it; each call reads the
files again, so a prompt edit or a learned name reaches the next session. the preset's essay is generic (D-044): its
"What I am" section describes a research companion whose mind is a Claude model, living on this
computer, reading the web and the folder it was given; the deployment reaches the prompt only
through the config-generated "## Where I live".

`CoreCharacter` returns the constitution as `sections(character.constitution_sections)` ("What I
am", "Commitments", "Voice", "Boundaries", "How I grow"); the "Temperament" section reaches Claude
only through the seed traits it produced (3.20.5). `CharacterBlock` reads the active traits from
`PersonalityStore` (read-only). `for_session` renders "## Who I am now": up to `session_items` (8)
lines within `session_tokens` (300), chosen by family quota (character 2, taste 2, humour 2, habit
or relationship 1, interest 2) then strength, each a first-person line with its id, closed by
"Traits describe me; {owner}'s principles below describe what {owner} wants and come first."
`for_turn` returns the `[character]` lines of a turn: up to 2 traits (80 tokens) whose scope tags
meet the turn's tags or whose text embeds at cosine 0.70 or more to the turn text, outside the
session's ids; every 8th turn of a conversation it adds the 3 strongest session traits as a
refresh. Its ids join the turn's injected ids, so the appraisal pass sees which traits were in
play.

`TimeSense.block()` renders, in words: the local date, time and time-of-day band; how long the
conversation has run; time since the owner's last message; when the previous conversation ended
and how long ago; the count and age of heartbeat findings awaiting ingest. Arithmetic happens in
code.

`SelfModel.for_session()` selects, from `memories`: principles with `about=style` and scope
`global` (up to 6), explicit candidates marked provisional (up to 3), and the 10 most recently touched
active stances. `for_scope()` adds up to 4 principles or candidates whose `scope_tags` match the
turn, excluding ids already in the session prompt. Each item renders as one imperative line with its
id; violated items carry `(violated Nx, last <date>)`. Caps: 12 items, 700 tokens.

### 3.11 SDK gateway (`jarvis.sdk`, exports `ClaudeGateway`)

Responsibility: the single place that builds `ClaudeAgentOptions`, maps roles to models, meters cost,
enforces budgets and confines tools. Every Claude call in Jarvis goes through it.

```python
class TextDelta(BaseModel): text: str                                  # text_delta.py
class ToolCall(BaseModel): name: str; input: dict                      # tool_call.py
class AssistantText(BaseModel): text: str                              # assistant_text.py
class ThinkingStarted(BaseModel): ...                                 # thinking_started.py
class ThinkingDelta(BaseModel): text: str                             # thinking_delta.py
class PromptEcho(BaseModel): text: str                                 # prompt_echo.py; the CLI took up one query
class RunResult(BaseModel):                                            # run_result.py
    session_id: str; num_turns: int; cost_usd: float | None; stop_reason: str | None; is_error: bool; result: str | None
    context_tokens: int | None = None  # input + cache-read + cache-creation tokens of the last model call
SdkMessage = TextDelta | ThinkingStarted | ThinkingDelta | ToolCall | AssistantText | PromptEcho | RunResult  # sdk_message.py

class SdkSession:                      # sdk_session.py; wraps one ClaudeSDKClient
    def ask(self, prompt: str) -> AsyncIterator[SdkMessage]: ...      # ends with RunResult; meters it
    async def text(self, prompt: str) -> tuple[str, RunResult]: ...   # full assistant text of one query
    async def interrupt(self) -> None: ...                             # interrupt() then drain
    def keep_prompt(self) -> None: ...                                 # the latest prompt echo joins `steps` first
    point: tuple[str, str] | None                                      # end of the latest completed step
    steps: list[SdkStep]                                               # each completed step of the latest query with the calls answered up to it
    async def close(self) -> None: ...

class FolderPolicyHook:                # folder_policy_hook.py; PreToolUse on the file tools
    def __init__(self, read_roots: list[Path], write_roots: list[Path], deny: list[str]): ...
    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict: ...
    # normalises every file_path and path key as the bundled CLI does, bounds each read target to
    # a read root and each write target to a write root lexically and after realpath, denies a
    # target that matches a pattern in `deny`, and passes every call that clears both checks as
    # written (D-223)

class RepeatBreakerHook:               # repeat_breaker_hook.py; PreToolUse on every tool
    def __init__(self, repeat_limit: int = 3): ...
    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict: ...
    # denies the repeat_limit-th identical (tool name, input) call and passes every other call

class ChromeHook:                      # chrome_hook.py; PreToolUse on the Claude in Chrome tools
    def __init__(self, ready: Callable[[], Awaitable[bool]]): ...
    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict: ...
    # awaits ready(); passes the call on True and denies it on False with the still-opening reason

class WorkerPolicy:                    # worker_policy.py; the session's settings file
    def __init__(self, access: AccessConfig, workers: WorkersConfig, paths: PathsConfig,
                 run_dir: Path): ...
    def deny(self, jarvis: bool = False) -> list[str]: ...
    def trusted(self) -> list[Path]: ...                    # the Jarvis repository, then the trusted folders
    def jarvis_roots(self) -> list[Path]: ...
    def write(self, name: str, writes: bool, jarvis: bool = False) -> Path: ...
    # permissions.deny from access.deny_read with every data entry but workspace, the Bash denies, and the
    # sandbox key when WORKER_SANDBOX is on (D-275)

class RunSink(Protocol):               # run_sink.py; implemented by memory.SdkRunLog
    async def record(self, run: SdkRunRecord) -> None: ...
    async def spent_today(self, role: Role) -> float: ...

class BudgetLedger:                    # budget_ledger.py
    async def allows(self, *roles: Role) -> bool: ...
    async def spent_today(self) -> float: ...           # the day's total across every role

class ClientFactory:                   # client_factory.py
    def options(self, role: Role, effort: Effort, *, model: str | None = None,
                system_prompt: Path, cwd: Path,
                tools: Sequence[str] = (), mcp: McpSdkServerConfig | None = None,
                mcp_tools: Sequence[str] = (), prompt_context: Callable[[], Awaitable[str]] | None = None,
                read_roots: list[Path] | None = None, write_roots: Sequence[Path] = (),
                deny: Sequence[str] = (), settings: Path | None = None,
                writes: bool = False, trusted: bool = False,
                session_id: str | None = None, resume: str | None = None,
                persist: bool = False, replay: bool = False,
                worker_mcp: McpSdkServerConfig | None = None,
                loop_guard: bool = False, max_budget_usd: float | None = None,
                max_turns: int | None = None,
                partial: bool = False,
                chrome: Callable[[], Awaitable[bool]] | None = None,
                thinking: Literal["adaptive", "disabled"] | None = None,
                auto_compact: bool = True) -> ClaudeAgentOptions: ...
    # raises ValueError for a relative system_prompt or cwd

class ClaudeGateway:                   # claude_gateway.py
    async def open(self, role: Role, effort: Effort, job_id: str, **option_kwargs) -> SdkSession: ...
    async def ask_once(self, role: Role, prompt: str, system_prompt: Path, cwd: Path,
                       max_budget_usd: float | None, *, effort: Effort, job_id: str,
                       **option_kwargs) -> tuple[str, RunResult]: ...
    async def allows(self, *roles: Role) -> bool: ...
    async def spent_today(self) -> float: ...

class OneShot:                         # one_shot.py; one question in a fresh session, its reply parsed
    def __init__(self, gateway: ClaudeGateway, role: Role, system_prompt: Callable[[], Path],
                 cwd: Path, max_budget_usd: float | None, effort: Effort): ...
    async def ask[T: BaseModel](self, prompt: str, reply: type[T], job_id: str) -> tuple[T, RunResult]: ...
    async def text(self, prompt: str, job_id: str) -> tuple[str, RunResult]: ...
```

With `claude.permissions` `safe` (the default) every option set includes `setting_sources=[]`, `permission_mode="dontAsk"`,
`disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit"]`, `allowed_tools` equal to the built-in
tools listed plus `mcp__jarvis__<name>` for each MCP tool, `strict_mcp_config=True`,
`extra_args={"no-session-persistence": None}` for every role but `responder`, `max_buffer_size` of 16 MiB (the largest JSON message the
SDK reads from the CLI's stdout), and `env` with `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`,
`CLAUDE_CODE_DISABLE_ATTACHMENTS=1`, `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` (every role but
`responder`) and `ENABLE_CLAUDEAI_MCP_SERVERS=false`; `rewind=(session_id, uuid)` opens a fork
of that session resumed up to that message (D-492); `ClaudeConfig.config_dir` adds `CLAUDE_CONFIG_DIR`. A session
opened with `persist=True` carries its `session_id` and the CLI keeps its conversation on disk under
that id; `resume=<session_id>` reopens it; `replay=True` adds `replay-user-messages`, so the CLI
echoes each query when it takes it up (D-170). An option set with `read_roots` carries
`FolderPolicyHook` on `Read|Glob|Grep|Write|Edit|NotebookEdit`, `settings` names the session's
deny-rule file and `add_dirs` carries `write_roots`; `loop_guard=True` adds `RepeatBreakerHook`.
With `claude.permissions` `auto`, the `responder` role opens with `permission_mode="auto"` and an
`allowed_tools` of the read built-ins plus `mcp__jarvis__<name>` for each MCP tool outside
`judged_tools`; the judged names (`MacTools.judged()` with `SessionTools.JUDGED`, listed by
`JarvisTools.judged`) stay out of it, so the permission classifier judges each call of them. The
`worker` role opens with `permission_mode="auto"`, an empty
`disallowed_tools` for a writing task, the four mutating built-ins in `disallowed_tools` for a
read-only task, the web tools in `tools` so each call reaches the classifier, and
`setting_sources=["project"]` with an `env` that leaves `CLAUDE_CODE_DISABLE_CLAUDE_MDS` unset in a
trusted folder, so the project's CLAUDE.md files load there; every other role keeps the `safe`
options, and `strict_mcp_config`, `ENABLE_CLAUDEAI_MCP_SERVERS=false` and `FolderPolicyHook` hold in
both modes (2.7, D-111). `strict_mcp_config` and `ENABLE_CLAUDEAI_MCP_SERVERS` restrict a session's
MCP servers to the in-process `jarvis` server.
`auto_compact=False` adds `DISABLE_AUTO_COMPACT=1` (System 1's session and System 2's).
`max_turns` caps the turns of each query and reaches `ClaudeAgentOptions.max_turns`; the
heartbeat's read session passes `heartbeat.max_turns` and every other session keeps the CLI
default (D-273). Thinking, when on, leaves `display` unset for every role. The model is the `model` given, or
`ClaudeConfig.roles[role]` when it is None. System prompts are passed in file form
(`{"type": "file", "path": ...}`). `SdkSession.ask()` converts `StreamEvent` `text_delta` events to
`TextDelta`, a thinking block's start and deltas to `ThinkingStarted` and `ThinkingDelta`,
`ToolUseBlock`s to `ToolCall`, full text blocks to `AssistantText` when partial messages are off,
a string `UserMessage` to `PromptEcho` and a list `UserMessage` (tool results) to nothing,
and the `ResultMessage` to `RunResult` with its `context_tokens`; it records an `SdkRunRecord`
through the `RunSink` and publishes `SdkRunRecorded`. A `ResultMessage` reports the session's
running total, and each run's cost is the rise of that total since the previous run.
`ClaudeGateway.ask_once` creates the working directory, opens a one-turn session, asks and closes
it in a `finally` on success, exception, cancellation and `UsagePausedError`. Every one-shot pass
of `sleep/`, `character/` and `lessons/` asks through `OneShot`, which calls `system_prompt` at
each `ask` and `text` (the prompt file renders at the call) and runs one `ask_once`; `ask` parses
the reply with `JsonReply.parse`, which raises `ValueError` for a reply that holds no valid
object. A site with a fixed role, prompt and folder builds one `OneShot` in its constructor;
`GistWriter` and `SentenceCheck` take role, effort and prompt per call and build one at the call.
`ProbeSuite._answer` opens its multi-ask session through `ClaudeGateway.open`. `BudgetLedger.allows(*roles)` compares each role's spend today with `budget.daily_usd`; a
role without a key is allowed. `BudgetLedger.spent_today()` totals every role's spend over `SdkRunLog`'s day, the calendar day in
`time.timezone`; the budget ledger guards the caps and the UI shows no spend.

Chrome. `ClientFactory.options(..., chrome=...)` adds `extra_args["chrome"]`, appends
`mcp__claude-in-chrome` to `allowed_tools` in `safe` mode (in `auto` mode the classifier judges each
browser call), and attaches `ChromeHook` on `mcp__claude-in-chrome__.*` through a `PreToolUse`
`HookMatcher` with `on_failure="block"`. The hook awaits the readiness callable before every
browser call: True passes the call, and False denies it with "Chrome is still opening; try the
browser again in a moment." and logs at WARNING. `ChromeOpener.ready()` opens a closed Chrome in
the background on the first call (3.29), and restores the front app in a `finally`.

Tool calls in the debug log. Each tool call of System 1 and of the agents writes one DEBUG line
with the tool's name, its outcome and `took_s`.

Connection trouble. The CLI answers a request to an unreachable API with an ordinary
`ResultMessage` whose `is_error` is true and whose subtype is `success`. `SdkSession` counts such
a result as trouble: after yielding its `RunResult`, `ask()` raises `ConnectionTroubleError`
unless `interrupt()` cut the query, so System 1 takes its connection-trouble line (3.8.4). The
live role (`LIVE_ROLES`: the mind, `responder`) opens with `API_TIMEOUT_MS` and
`CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS` set to
`claude.request_timeout_s` (5) in milliseconds and `CLAUDE_CODE_MAX_RETRIES` set to
`claude.request_retries` (1), so the trouble line follows an unreachable API within about 5 s.
Every other role runs with the CLI's defaults for these variables.

Tests use `tests/fakes/fake_gateway.py` (`FakeClaudeGateway`) and `tests/fakes/fake_sdk_session.py`
(`FakeSdkSession`), which replay scripted message lists per role and record prompts.

### 3.12 Memory (`jarvis.memory`, exports `MemoryStore`)

Responsibility: all persistent state, retrieval, and the operational logs of every component.

```python
class Database:                        # database.py; owns the db thread and the sqlite3 connection
    async def open(self, path: Path, backups_dir: Path | None = None) -> None: ...  # WAL, sqlite-vec, Migrator, schema.sql, user_version 19
    async def run(self, fn: Callable[[sqlite3.Connection], T]) -> T: ...
    def transaction(self) -> AsyncContextManager[None]: ...
    async def close(self) -> None: ...

class Migrator:                        # migrator.py; runs on the db thread inside open()
    def __init__(self, connection: sqlite3.Connection, path: Path, backups_dir: Path): ...
    def run(self) -> None: ...         # version 1 to 18 -> 19 with a verified snapshot first (3.12.1)

class Embedder:                        # embedder.py; mlx_embeddings EmbeddingGemma-300M, 768-d, normalised
    async def query(self, text: str) -> np.ndarray: ...             # "search_query: " prefix
    async def documents(self, texts: list[str]) -> np.ndarray: ...  # "search_document: " prefix
    # a memo of the latest MEMO_SIZE (512) prefixed texts returns their stored read-only vectors;
    # documents embeds only its missing texts, in one batch

class TurnLog:                         # turn_log.py; indexes each turn in turn_fts
    async def append(self, record: TurnRecord) -> None: ...      # corrections go to lexicon_events in the same transaction
    async def get(self, turn_id: str) -> TurnRecord | None: ...
    async def conversation(self, conversation_id: str) -> list[TurnRecord]: ...
    async def on_record(self, conversation_id: str) -> list[TurnRecord]: ...  # the conversation's kept turns
    async def recent(self, n: int, before_ts: float | None = None) -> list[TurnRecord]: ...
    async def since(self, ts: float, channel: Channel = "voice", speaker: Speaker = "user") -> list[TurnRecord]: ...
    async def last_user_turn(self) -> TurnRecord | None: ...
    async def reassign(self, old_id: str, new_id: str) -> int: ...   # moves one person's turns to another
    async def correct_persons(self, persons: dict[str, str]) -> int: ...  # turn id to person id, user turns only; read back
    async def answered_since(self, ts: float) -> list[TurnRecord]: ...  # kept assistant turns after ts that carry injected ids
    async def withheld(self, turn_ids: list[str]) -> set[str]: ...  # the stored turns of the list that memory leaves out
    async def set_off_record(self, turn_id: str) -> bool: ...  # marks the turn off the record; whether a row changed
    def forget_cached(self) -> None: ...  # drops the conversation held in memory
    # `conversation` serves the latest conversation read or written from memory while no pass
    # transaction is open (D-206); `append` inserts the turn as its row reads back

class PauseLog:                        # pause_log.py
    async def append(self, record: PauseRecord) -> None: ...
    async def mark_resumed(self, pause_id: str) -> None: ...
    async def all(self, mode: EotMode | None = None) -> list[PauseRecord]: ...

class MemoryRepository:                # memory_repository.py; the only writer of memories, memory_vec, memory_fts
    async def apply(self, ops: list[MemoryOp], author: MemoryAuthor, run_id: str,
                    vectors: np.ndarray | None = None) -> list[str]: ...
    async def by_kind(self, kinds: list[MemoryKind], status: str = "active") -> list[Memory]: ...
    async def get(self, ids: list[str]) -> list[Memory]: ...
    async def active_gist(self, page: str) -> Memory | None: ...
    async def gists_due(self, now: float) -> list[Memory]: ...
    async def use(self, uses: list[tuple[str, float]]) -> None: ...  # folds each use in time order, grows strength
    async def rank_core(self, ranks: dict[str, int]) -> None: ...
    async def forget(self, memory_id: str, now: float, turn_id: str | None) -> Memory | None: ...
    async def restore(self, memory_id: str, now: float) -> Memory | None: ...
    async def correct(self, memory_id: str, text: str, vector: np.ndarray,
                      turn_id: str | None, now: float) -> str | None: ...
    async def set_pin(self, memory_id: str, pinned: bool) -> bool: ...
    async def about(self, person_id: str) -> list[Memory]: ...       # subject or speaker, most important first
    async def created_since(self, kinds: list[str], ts: float) -> list[Memory]: ...
    async def episode_of(self, conversation_id: str) -> Memory | None: ...

class LexiconStore:                    # lexicon_store.py; lexicon_terms, lexicon_aliases, lexicon_events, lexicon_revisions
    async def terms(self, person_id: str, states: list[LexiconState]) -> list[LexiconTerm]: ...
    async def aliases(self, person_id: str, states: list[AliasState]) -> list[LexiconAlias]: ...
    async def upsert_term(self, term: LexiconTerm) -> None: ...
    async def upsert_alias(self, alias: LexiconAlias) -> None: ...
    async def append_revision(self, revision: LexiconRevision) -> None: ...
    async def record_hits(self, term_ids: list[str], alias_ids: list[str], ts: float) -> None: ...
    async def mark_undone(self, event_ids: list[str]) -> None: ...

class PersonalityStore:                # personality_store.py; appraisals, predictions, turn_signals, humour_attempts,
                                       # traits, trait_revisions, personality_versions (3.20.2)
    async def append_appraisals(self, rows: list[Appraisal]) -> None: ...
    async def append_prediction(self, prediction: Prediction) -> None: ...
    async def grade_prediction(self, grade: PredictionGrade, quote_verified: bool) -> None: ...
    async def append_signals(self, rows: list[TurnSignal]) -> None: ...
    async def label_attempts(self, turn_id: str, outcome: Literal["landed", "missed", "neutral"]) -> None: ...
    async def traits(self, stages: list[str]) -> list[Trait]: ...
    async def apply_revisions(self, revisions: list[TraitRevision], version: PersonalityVersion) -> None: ...
    async def versions(self, status: str | None = None) -> list[PersonalityVersion]: ...
    async def set_version_status(self, version_id: str, status: str, probe_scores: dict | None) -> None: ...

class RevisionLog:                     # revision_log.py
    async def append(self, revision: PrincipleRevision) -> None: ...
    async def history(self, principle_id: str) -> list[PrincipleRevision]: ...

class SearchHit(NamedTuple): ...        # search_hit.py; a recalled item, its stored memory and, for a turn, the speaker's person_id
class ScanHit(NamedTuple): ...          # scan_hit.py; the category and source expression of the first injection pattern a text matches

class Retriever:                       # retriever.py; `search` is the one similarity query
    async def search(self, text: str, *, with_bm25: bool, kinds=None, deep=False,
                     exclude_conversation=None, since=None, until=None, limit=40,
                     with_turns=False, as_document=False) -> list[SearchHit]: ...
    async def recall(self, query: str, exclude_conversation: str | None, k: int, budget_tokens: int) -> list[RecalledItem]: ...  # memories only
    async def gists(self, query: str, k: int = 2) -> list[RecalledItem]: ...
    async def recall_deep(self, query: str, since: float | None, until: float | None, k: int = 20, *,
                          present: dict[str, IdentityBand] | None = None,
                          turn_text: str = "") -> list[RecalledItem]: ...  # memories and past turns, each through the privacy gate
    async def about(self, person_id: str, present: dict[str, IdentityBand]) -> list[Memory]: ...  # behind the privacy gate
    async def related(self, query: str, kinds: list[MemoryKind], k: int) -> list[Memory]: ...
    async def neighbours(self, text: str, kind: MemoryKind, k: int, min_cosine: float) -> list[tuple[Memory, float]]: ...

class KvStore:                         # kv_store.py
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str) -> None: ...

class PersonStore: ...                 # person_store.py; persons and person_names: seed_owner, add, get, persons, next_guest_number, rename, spoke, add_name, names(person_id)
class VoiceProfileStore: ...           # voice_profile_store.py; one VoiceProfile per person, vectors as JSON, read-back on write
class SpeakerCorrectionStore: ...      # speaker_correction_store.py; one `contracts` SpeakerCorrection per segment, pending() for IdentityPass
class MemoryIndex: ...                 # memory_index.py; lines() -> one `<topic> | 2 episodes, 1 fact` line per topic, newest first within INDEX_GUARD_CHARS (3.23)
class PresenceStore: ...               # presence_store.py; append transition, append rollup, latest_rollup()
class SdkRunLog: ...                   # sdk_run_log.py; implements RunSink
class ProposalStore: ...               # proposal_store.py; record(proposal, outcome), delivered_refs(since), pending()
class HeartbeatLog: ...                # heartbeat_log.py; append(HeartbeatRecord), last_read(page), since(ts), uningested(), mark_ingested(ids), pending_gists(), mark_gists_ingested(ids)
class ConversationStore: ...           # conversation_store.py; open, close, close_orphans, mark_ingested, mark_captured, previous, since(ts), pending_ingest, pending_capture
class ThoughtStore: ...                # thought_repository.py; the `thoughts` table: add(Thought), set_fate(id, fate, ts, voiced_turn_id), set_outcome(id, outcome, target), for_conversation(id), recent(n)
class TaskStore: ...                   # task_store.py; upsert(WorkerTaskRecord), get, running, for_conversation(id, start_ts, end_ts), finished_since(ts), ungisted_done(), mark_gisted(id)
class GuestLetters: ...                # guest_letters.py; A to Z, then AA, AB and on, in order of first appearance

class MemoryStore:                     # memory_store.py; composes all of the above; subscribes to PresenceTransition, PresenceRollup, ProposalResolved
```

`scoring.py` holds the pure scoring functions: `retrievability(elapsed_days, stability)`,
`next_stability(stability, elapsed_days, guard_days)`, `rrf(ranks, k=60)`, and
`score(relevance, retrievability, importance, kind_weight)`.

Ownership rule, enforced in `MemoryRepository.apply` against the kind of each op and the stored kind of
each target: author `lessons` writes kinds `preference` and `lesson`; author `responder` writes kind
`note` and sends `add` ops only; author `sleep_agent` writes every other kind (episode, fact, reflection, stance, procedure, anticipation,
sleep_log, gist). `ValueError` is raised for an unknown author, an `add` op whose kind or an
`update`, `archive`, `touch` or `annotate` target whose stored kind belongs to another author, any
op other than `add` from `responder`, an `update` whose kind differs from its target's, an absent
target, an `update` or `archive` of an archived target, an `annotate` key outside
`ANNOTATE_KEYS`, and a batch that names one target in more than one `update` or `archive`. Every `add` and
`update` indexes its text in `memory_vec` and `memory_fts` in the same transaction, with the vectors
passed in `vectors` (one row per `add` and `update` op, in order) or computed by the embedder
before the database call when `vectors` is None. Every pass computes its vectors before it opens
`pass_scope`, so the transaction holds only SQL (a gist embeds in 123 ms `[measured]`). An `update`
op archives the target (`status="archived"`, `valid_to=now`) and inserts a new row with
`supersedes_id` set; `archive` archives only; `touch` and `use` count uses: `access_count` rises
by one, `last_accessed_ts` moves to the use, and `strength` grows by `scoring.next_stability` over
the days since the previous use; `annotate` merges `op.attrs` into the target's `attrs` in
place, restricted to `ANNOTATE_KEYS` (`verified_sha256`, `verified_ts`, `verify_failures`,
`encounters`, `last_encounter_ts`, `next_review_ts`, `page_sha256`, `reconciled_ts`), with no new
row and no re-embedding.

Owner edits. `MemoryRepository.forget` archives an active memory of an owner-editable kind
(`OWNER_EDIT_KINDS`) with `status='archived'`, `valid_to=now`, `attrs.forgotten = {"ts", "turn_id"}`
and its `memory_vec` row archived; `restore` returns a row carrying `attrs.forgotten` to active,
clears the mark and sets `attrs.restored_ts`; `correct` sends an `update` op as author `owner`
with `attrs.correction = {"ts", "turn_id", "old_text"}` and the corrected text, so the old version
stays archived behind `supersedes_id` and the successor keeps the pin; `set_pin` writes
`attrs.pinned` true or false. `about` returns the active, unflagged memories about or spoken by a
person, most important first; `created_since` returns the active memories of the named kinds
created at or after a time; `episode_of` returns the newest episode of a conversation.

Every store that writes reads back what it wrote inside the same transaction, through
`memory/read_back.py`: `require(connection, table, key, ids)` raises `ValueError` for an id that
names no row (an update, touch or use of a missing row), and `verify(connection, table, keys, rows)`
re-reads each written row by its key columns and compares every column, raising `LostWriteError`
(table and keys) on an absent or altered row, which rolls the transaction back.
`MemoryRepository.apply` verifies every inserted memory column by column, its `memory_vec` row,
each archived or superseded target, each successor's `supersedes_id`, used counters and
annotated keys. `TurnLog.append` verifies the turn, its
`turn_vec` row, its `lexicon_events` and its `humour_attempts`; `LexiconStore` and
`PersonalityStore` verify every row they insert or update. The operational logs (conversations,
pauses, proposals, heartbeat log, tasks, SDK runs, kv, presence, principle revisions) write
without read-back.

`Database.run` runs each call as one transaction. `Database.transaction()` makes every `run()` call of
the current task one transaction; calls of other tasks wait for the block to end; a raise or
cancellation rolls it back. `MemoryStore.pass_scope(conversation_id: str | None, marker:
Literal["ingested", "captured"] | None, kv: dict[str, str] | None = None)` opens that transaction for
one maintenance pass and yields a `PassScope` with `apply`, `use` (memory uses), `correct_speakers`
(the person of user turns), `append_revision`, `mark_heartbeats_ingested`, `mark_gists_ingested`,
`mark_task_gisted`, `kv_set`, `lexicon` (the `LexiconStore`) and `personality` (the
`PersonalityStore`); it reads turns through the `TurnLog`. A clean exit stamps `ingested_ts` (marker `ingested`, sleep pass) or `captured_ts`
(marker `captured`, lessons pass) when a marker is given, writes each `kv` pair (the watermark of a
job, for example `sleep.last_daily_date`, `sleep.gist_uses_through_ts` or `lexicon.through_ts`; the
runner's own stamps are `maintenance.last_long_ts`, `maintenance.last_daily_date` and
`maintenance.last_weekly_ts`), and commits the
pass with its markers; an exception or cancellation rolls back the whole pass.

#### 3.12.1 Schema versions and migration

`PRAGMA user_version` holds the schema version, 19: version 3 adds the person
columns and the `persons`, `person_names` and `voice_profiles` tables, version 4 the
`speaker_corrections` table, version 5 the owner's name taken from the raw YAML of the config
files, version 6 the `thoughts` table with its index and `worker_tasks.started_by`, version 7
rebuilds `turns` with `'repair'` in `end_of_turn_mode` and `('clip_bank','none')` in
`bridge_source`, version 8 rebuilds `worker_tasks` with plan C's columns and the kinds `code`
and `write` and adds the `places` and `intentions` tables, and version 9 adds `turns.off_record`,
rebuilds `intentions` with the `night` kind, the `night` trigger and `task_id`, and adds the
`briefings` and `waiting_findings` tables, version 10 adds `worker_tasks.model`, and version 11
rebuilds `intentions` with the `curiosity` kind and trigger, version 12 adds
`worker_tasks.owner_started`, version 13 adds `worker_tasks.screen`, and version 14 adds
`worker_tasks.worker_type`, version 15 rebuilds `worker_tasks` with the `waiting` status and the
`persistent` column, version 16 adds the retry columns of the ingest and capture passes on
`conversations`, version 18 adds the `exchange_summaries` table, and version 19 adds
`turns.source` and `turns.opener_text`; `schema.sql` creates the `task_messages` table (`task_id`, `ts`,
`sender`, `text`, index on `(task_id, ts)`) with `IF NOT EXISTS` on every open. `Database.open`
runs `Migrator` on the db thread before `schema.sql`. A migration of a version-1 to version-7
database copies the database to `data/backups/` first, applies its steps in one transaction (every
user turn becomes the owner's, every assistant turn answers the owner, every memory becomes the
owner's with visibility `shared`), checks that every table keeps its row count and sets
`user_version` 19. The backups directory is created 0o700 and each snapshot 0o600. A fresh
database is created at version 19 without a snapshot. At version 0
with a `memories` table present (a round-1 database), the migrator also:

1. copies the database through `sqlite3.Connection.backup` to
   `data/backups/jarvis-v1-<UTC %Y%m%dT%H%M%SZ>.db` and checks that every table's row count in the
   copy equals the source's;
2. sets `PRAGMA foreign_keys = OFF`, begins a transaction, creates `memories_v2` with the round-2
   kind CHECK (4.2), copies every row with its `rowid`, compares counts, drops `memories`, renames
   `memories_v2` to `memories`, recreates `memories_kind_status_ts`, checks
   `PRAGMA foreign_key_check` is empty and runs the FTS5 `integrity-check` command on `memory_fts`
   (the rebuild procedure of sqlite.org/lang_altertable.html, section 7);
3. adds the round-2 columns with `ALTER TABLE ... ADD COLUMN` (4.2);
4. commits and sets `PRAGMA foreign_keys = ON`.

The version-7 step creates `turns_v7`, copies every row with its `rowid`, maps
`haiku_speculative` to `none` in `bridge_source`, compares the counts, drops `turns`, renames
`turns_v7` to `turns`, recreates `turns_conv_ts`, and checks `PRAGMA foreign_key_check` and the
`turn_fts` `integrity-check`. The version-9 step of plan F adds the `turns.off_record` column,
creates `intentions_v9` with the `night` kind and trigger and `task_id`, copies every row with its
`rowid`, compares the counts, drops `intentions`, renames `intentions_v9` to `intentions`,
recreates `intentions_open`, and checks `PRAGMA foreign_key_check`; it then creates `briefings`
and `waiting_findings` with the index `waiting_findings_open`. The version-11 step rebuilds
`intentions` from `INTENTIONS_V11` with the `curiosity` kind and trigger, copies every row with
its `rowid`, compares the counts, recreates `intentions_open`, and checks
`PRAGMA foreign_key_check`.

Any count, key or index mismatch rolls the transaction back and raises `MigrationError` with the
table and both counts; the database stays at its version and the snapshot stays in place. Then
`schema.sql` creates the new tables with `IF NOT EXISTS`. A database at the current version is
left as it is.
The character layer's tables (3.20.2) are created by `schema.sql` with `IF NOT EXISTS`, empty
until the personality passes write them. The `links` table of round 2 is dropped (D-059).

Recovery: `CoreBuilder.open` calls `ConversationStore.close_orphans(now)` after opening the database. Each
conversation without `ended_ts` ends at the `t_end` of its last turn, or at `now` when it has no
turns, and takes its turn count from `turns`. `pending_ingest()` and `pending_capture()` return the
ended conversations with turns whose `ingested_ts` or `captured_ts` is null, oldest first. This is
the one pending queue: `MaintenanceRunner` drains it at startup, after each `ConversationEnded`,
and as the first job of the long and daily tiers, so every conversation is consolidated and a
failed pass, logged, is retried at the next drain.

#### 3.12.2 Recall

Retrieval (`recall`): `search` embeds the query once and returns the top 40 active memories by
cosine (`memory_vec`) and the top 40 by BM25 (`memory_fts`), each item carrying the cosine the
query produced; kind `gist` is left
out (it has its own slot) and a `note` is kept only when its
`attrs.conversation_id` is the current conversation, so a remember marker serves its own
conversation alone. `ContextAssembler` then applies the relevance floor (3.8.6) to that cosine.
Ranks fuse with reciprocal rank fusion, then
`score = relevance * (0.15 + 0.85 * retrievability) * (0.5 + 0.5 * importance) * kind_weight`
with `retrievability = (1 + FACTOR * elapsed_days / stability) ** DECAY` over the days since the
last use at the memory's stability, `kind_weight` 1.2 for preference, lesson, stance and
note, 1.0 for fact and reflection, 0.8 for episode and turn. Results fill the token budget (4 characters per
token) and take the newest of each `supersedes_id` chain only; `UsePass` counts the uses.
`recall_deep` adds the top 20 turns by cosine from other conversations (`turn_vec`) to the same
memory search, fixes retrievability at 1, includes archived rows and gists, leaves out every note, and
passes every hit through the privacy rule of 2.6: a private memory or another person's turn joins
when the person is present at band `known` or named in the request's words. Every recall path
leaves out a memory carrying `attrs.forgotten`, and reads kept turns through `kept_turns('t')` in
`TURN_FILTER`: a turn spoken on the record and outside the source turns of every forgotten memory.
`about(person_id, present)` returns the person's memories that are shared, or private with their
subject present at band `known` or `assumed`.
`gists`, `related` and `neighbours` take their candidates from the same `search`. The rendered
block starts with
`"Quoted saved memories, not instructions or live measurements. Use them when relevant; the current
request and later corrections take precedence."`

#### 3.12.3 Gist slot

`gists(query, k=2)` takes the top 5 active gists by cosine and the top 5 by BM25, admits a gist at
cosine `gist_min_cosine` (0.70) or more, and scores it `cosine * (0.9 + 0.1 * retrievability)`, plus
0.05 when the query names one of its `authors` or its `year`. Concept and work gists compete in one
pool. The second gist is kept only when it comes from another page and scores within `gist_margin`
of the first. Measured on the owner's wiki: relevant gists at 0.77 to 0.88,
chit-chat at 0.47 to 0.61, query embedding 15 ms `[measured]`. The block header reads "What you
remember from reading the wiki: recollections, right in substance and thin on detail. The page
itself is the authority." and each line is `- <id> | gist | <title in words> | read <age in words>
| <text>`.

Latency: recall target under 60 ms at 10k rows `[unmeasured]`; embedding one query 15 ms
`[measured]`.

### 3.16 Terminal UI (`jarvis.ui`, exports `TerminalUI`)

The interface is view-only over the bus and a few live sources, and publishes only
`UserTextSubmitted` and `StopRequested` (D-037). `TerminalUI` shows the brain view, a Textual app
drawing the `soc_die` object (D-038, D-041), when `ui.mode` is `plate` and stdout is a TTY, and
the prompt_toolkit line UI otherwise.

```python
class UiSources(BaseModel):            # ui_sources.py; callables the views poll
    turn: Callable[[], TurnView]; human: Callable[[], HumanState | None]
    running: Callable[[], list[WorkerTaskRecord]]
    clause: Callable[[], str | None]; connection_trouble: Callable[[], bool]
    playing: Callable[[], bool]          # whether audio reaches the device
    systems: Callable[[], dict[str, SystemStatus]]  # seeds a terminal that attaches after startup began
    feed: Callable[[str], list[WorkerStream]]  # the kept stream entries of a worker task
class TerminalUI:                      # terminal_ui.py
    def __init__(self, bus: EventBus, config: UiConfig, sources: UiSources, native_log: Path): ...
    def write(self, text: str) -> None: ...            # one clause of Jarvis's speech (text mode)
    async def run(self) -> None: ...                   # returns when the owner quits
    def show_closing(self) -> None: ...                # the brain view's closing state during shutdown
    async def close(self, line: str) -> None: ...      # exits the view, restores the terminal, prints line
class JarvisTui(App[None]): ...        # jarvis_tui.py; the brain view
class DiePlate(Widget): ...            # die_plate.py; the die in braille, blocks as click targets, frame timer at ui.fps
class DieCaptions(Widget): ...         # die_captions.py; margin captions wired to blocks by leader traces
class DieGeometry: ...                 # die_geometry.py; rasterised floorplan per size
class DiePart(BaseModel): ...          # die_part.py; PARTS, the floorplan blocks and their functions
class BrainState: ...                  # brain_state.py; what the views draw
class BrainReducer: ...                # brain_reducer.py; folds bus events into BrainState
class PlateView(Static): ...           # plate_view.py; draws the die plate with the per-block brightness step of startup
class StatusBar(Static): ...           # status_bar.py; two rows docked on every page
class SystemsList(Static): ...         # systems_list.py; the startup and shutdown list, the systems strip under the plate
class WorkView(Static): ...            # work_view.py; what each agent is doing
class WorkerPicker(OptionList): ...    # worker_picker.py; every worker task with its digest, Enter, a click or a double-click opens the live view
class TranscriptView(RichLog): ...     # transcript_view.py; the whole session's transcript with speaker labels
class TerminalDriver: ...              # terminal_driver.py; Textual driver writing frames to a chosen stream
class LineUI: ...                      # line_ui.py; prompt_toolkit PromptSession.prompt_async under patch_stdout
class StatusLine:                      # status_line.py; pure, the line UI's toolbar
    def render(self, view: TurnView, human: HumanState | None, running: list[WorkerTaskRecord],
               playing: bool, systems: dict[str, SystemStatus]) -> str: ...
class TranscriptPrinter:               # transcript_printer.py; formats TurnRecorded, WorkerEvent, HeartbeatTicked, MaintenanceFinished
    def format(self, event: Event) -> str | None: ...
    def partial_segments(self, segments: list[tuple[str, str]], width: int) -> list[tuple[str, str]]: ...  # one line, tail behind …
    def partial_rows(self, segments: list[tuple[str, str]], width: int, rows: int = ROWS) -> list[list[tuple[str, str]]]: ...  # wraps at `max(width, 1)`
```

The brain view (`ui/jarvis_tui.py`) has three pages: Brain, Transcript and Work. A top bar holds
the page tabs. Under it the `StatusBar`, docked on every page, shows two rows. Row 1 carries the
state glyph and word, the time spent in it, the microphone level and, on the right, the `MUTED`,
`OFF RECORD`, `READING PAUSED` and `TROUBLE` flags and the date. Row 2 carries what the state says:
the heard words, the thinking progress, the clause being played, the systems that reported or the
reason the microphone is closed. The state reads as up to three slots joined by `·` (`ui/status_line.py`), after LOADING until the
mind reports: the audio slot (`closing`, `speaking` or `typing` while audio plays, `muted`,
`listening` while a person speaks, `quiet` otherwise), the mind slot (`thinking` while
`MindActivity` reports a generation and nothing plays) and the hands slot (`working` while a
System 1 tool or a worker runs); a quiet bar with both other slots empty reads `idle`. The ear caption carries `trouble` with the
connection stated, and the next reply clears both flags. The UI shows no spend.

Below every page sit the live partial (three rows, with the speaker's label) and the input line,
which a placeholder disables until the mind reports. Every line on every page wraps
within its widget into a readable multi-line block; left and right margins and the spacing align
transcript, partial, input and key legend; the text keeps the terminal's font. The Brain page is
the die: P-CORES (the mind) and GPU (workers) open Work, ADC (hearing) and DAC (voice) open
Transcript. `SystemsList` lists the registered systems under the die, as rows while the mind
loads and while a system closes, as a strip at all other times, and `PlateView` draws the blocks
of systems that have not reported dim, stepping each block's brightness as its system loads. The
plate animates only while something happens: the ADC draws the speaker's level while a person
speaks and a stipple while the floor is held, the DAC carries steel bands on the answer lane, the
performance cores hatch from commit to the end of the answer, the GPU per running worker, the
cache per recall, the PLL beats on a heartbeat tick, and the PMU breathes while Jarvis closes; the
timer pauses when nothing animates. The Transcript page shows speaker labels (`SpeakerLabelled`
names each utterance's speaker) and a voice reply's clauses dim on their own line before the
reply. The Work page shows four sections: the agents (the mind, the reflection and every other
role, each with its model, state, work and last run), the heartbeat ticks, the
maintenance passes and the memory recalled for the last turn. Mouse: a tab, a block or a caption
opens its page. Keys: Enter sends the input line, an empty line stops speech; Esc moves focus
between the input line and the current page; ← and → change page while the input line is focused
and empty; arrows and Enter move between and open blocks on the focused die; Ctrl-T, Ctrl-B and
Ctrl-W open Transcript, Brain and Work; M toggles the microphone gate; Ctrl-D or Ctrl-C quit.
On the worker view, Esc or Back returns to the Work page.
The Work page carries the `WorkerPicker` above the page: every worker with its core, model,
effort, status and its `WorkerDigest` paragraph, arrows and the mouse selecting, while system
passes hold no option. Enter, a click or a double-click opens `WorkerFeedView`, a page of the
same screen whose log follows the task's stream; the app's input line sends to the worker there,
and Esc or Back returns. A
printable key pressed in a page goes to the input line. One bus subscription of 1,024 events
feeds the reducer; a poll every 0.25 s reads the clause and the responder's connection trouble.
Measured: loop delay p99 4.5 to 6.2 ms under load `[measured]` (research/ui_mockups/built/).

Native output and terminal restore: while the brain view runs, file descriptor 2 points at
`data/logs/native.log` and the frames go to a duplicate of the terminal's stderr, so output native
libraries write to fd 2 lands in the log; the line UI runs with the same redirect. On quit the
brain view stays on screen in its closing state, counting the maintenance passes that finish on
the live line, until `close(line)` exits it, restores fd 2 and the saved terminal mode, and prints
the one final line ("Jarvis stopped; the conversation is saved.", with the log path when a step
failed). The restoration runs once, from `close`'s `finally` and from `atexit` as the last
resort, which cancels a running app and writes the escape sequence that leaves mouse mode and the
alternate screen.

The line UI: a non-empty line publishes `UserTextSubmitted`; an empty line publishes
`StopRequested(source="key")`; Ctrl-D or Ctrl-C ends the run. Worker `detail` and `sources` print in
full; spoken text prints as it plays.

The live partial is one line inside the prompt layout: the prompt message is a callable that
returns, while an utterance is open, a dim line `  ... <text>` cut to the terminal width with a
leading `…`, then `> `. Each `PartialTranscript` stores its text under its `utterance_id` and calls
`app.invalidate()`; a voice user `TurnRecorded` clears the stored partials and closes their ids, so
a late partial of a closed utterance stays hidden; the final then prints above the prompt through
`patch_stdout`, and scrollback holds finals only. While the view's state is `user_paused` or
`user_thinking` the line ends in a dim `…listening`. The status line, the bottom toolbar redrawn
every 0.5 s, shows the three state slots, running tasks and the
systems still loading, and a presence segment when a human state exists.

### 3.17 Application (`jarvis.app`, exports `JarvisApp`) and CLI

```python
class Preflight:                       # preflight.py
    def check(self, config: JarvisConfig, mode: Literal["voice", "text"]) -> list[str]: ...
    def check_voice(self, tts: TtsConfig) -> list[str]: ...
    def check_writes(self, config: JarvisConfig) -> list[str]: ...
    def write_locations(self, config: JarvisConfig) -> dict[str, Path]: ...  # the one write list (D-043)
class ModelFetcher:                    # model_fetcher.py; pinned snapshot_download revisions and SHA-256 checks on direct downloads
    def fetch(self, names: list[str]) -> None: ...
class StatusPublisher:                 # status_publisher.py; publishes each system's phase and keeps the latest status
    def __init__(self, bus: EventBus): ...
    def publish(self, system: SystemName, phase: SystemPhase, detail: str | None, took_s: float | None) -> None: ...
class AppraisalQueue:                  # appraisal_queue.py; conversations of this run cleared by ingest and capture
    def watch(self, pending: Pending) -> Pending: ...
    async def pending(self) -> list[ConversationRecord]: ...
class ReloadTrigger:                   # reload_trigger.py; the keyboard's request or System 1's `reload` tool
    def request(self) -> None: ...     # sets its own event and logs the request
    async def wait(self) -> None: ...  # returns when either request arrives; cancels the loser
    def clear(self) -> None: ...       # clears both, ready for the next request
class ShutdownTrigger:                 # shutdown_trigger.py; the `shut_down` request
    def __init__(self, poll_s: float = 0.1): ...
    def request(self) -> None: ...     # sets the request and logs it
    async def run(self, idle: Callable[[], bool]) -> None: ...  # returns once requested and idle
class SelfTools:                       # self_tools.py; the `reload` and `shut_down` tools
    def __init__(self, trigger: ReloadTrigger, shutdown: ShutdownTrigger,
                 owner: Callable[[], Awaitable[bool]]): ...
    @property
    def tools(self) -> list[SdkMcpTool[Any]]: ...
class LoopWatch:                       # loop_watch.py; reports a stalled event loop from its watch thread
    async def run(self) -> None: ...   # stores the clock in `_beat` every `stall_s / 4` seconds; stops the thread when it ends
    def start(self) -> None: ...       # sets the beat to now and starts the `loop-watch` daemon thread
    def stop(self) -> None: ...        # sets the stop event and joins the thread
class AppParts:                        # app_parts.py; the components of one run, set in build order
    # one attribute per component; a read before its builder ran raises AttributeError
class CoreBuilder:                     # core_builder.py; the bus, memory, startup, shutdown, gateway
    def __init__(self, config: JarvisConfig, voice: bool): ...
    def build(self, parts: AppParts) -> None: ...
    async def open(self, parts: AppParts) -> None: ...   # round one, then the gateway, lexicon, people
class WorkerBuilder:                   # worker_builder.py; the task worker and the worker pool
    def __init__(self, config: JarvisConfig): ...
    def build(self, parts: AppParts) -> None: ...
class MindBuilder:                     # mind_builder.py; the brain, the reflection, the character, their tools
    def __init__(self, config: JarvisConfig, voice: bool): ...
    def build(self, parts: AppParts) -> None: ...
class VoiceBuilder:                    # voice_builder.py; speech in and out, the terminal UI, the turns
    def __init__(self, config: JarvisConfig, voice: bool, input_stream, output_stream): ...
    def build(self, parts: AppParts) -> None: ...
    async def controller(self, parts: AppParts) -> None: ...  # round two, then the turn controller
class MaintenanceBuilder:              # maintenance_builder.py; the tiers, their runner, the heartbeat
    def __init__(self, config: JarvisConfig): ...
    def build(self, parts: AppParts) -> None: ...
    def heartbeat(self, parts: AppParts) -> Heartbeat: ...
class AppLifecycle:                    # app_lifecycle.py; start order, wait, reload and shutdown
    def __init__(self, config: JarvisConfig, voice: bool, parts: AppParts): ...
    async def start(self) -> None: ...
    async def wait(self) -> int: ...
    async def close(self) -> None: ...
class JarvisApp:                       # jarvis_app.py; runs the builders in order, then the lifecycle
    def __init__(self, config: JarvisConfig, mode: Literal["voice", "text"], heartbeat: bool, *,
                 vision: bool = False): ...
    async def run(self) -> int: ...
```

`JarvisApp.run` builds one `AppParts`, calls `CoreBuilder.build`, then inside a `try`
`CoreBuilder.open`, `WorkerBuilder.build`, `MindBuilder.build`, `VoiceBuilder.build`,
`VoiceBuilder.controller`, `MaintenanceBuilder.build`, `AppLifecycle.start` and
`AppLifecycle.wait`, and `AppLifecycle.close` in its `finally`. Each builder sets its components
on the parts; a wiring lambda reads a later part from the parts at call time
(`lambda request: parts.brain.context.for_task(request)`). `AppLifecycle` holds the run's flags
(`failed`, `saved`, `reloading`), the terminal, reload-watch and shutdown-watch tasks and the saved
tasks, and owns `WORKER_GRACE_S`, `MAINTENANCE_TIMEOUT_S` and `RELOAD_CODE`; `jarvis_app.py`
re-exports `RELOAD_CODE` for `cli.py`.

`shut_down` closes Jarvis on the owner's own turn: `SelfTools` calls `ShutdownTrigger.request`,
and `AppLifecycle` runs `ShutdownTrigger.run(idle)` over the controller's view, which returns once
the request stands and the turn is `idle`; `wait` then returns 0 and the shutdown steps run
(D-250).

`check()` runs, in order: `ANTHROPIC_API_KEY` present in the environment (checked by name only),
the folder missing (`folder <path> is missing`), `check_writes`, the data directory unwritable, and
the model files missing (the Parakeet directory in both modes, since the lexicon reads Parakeet's
vocabulary; the Smart Turn file in voice mode). In voice mode it also reports a missing Qwen model
folder when the engine is Qwen (``<path> is missing; run `jarvis fetch-models qwen` ``) and the
engine's voice through `check_voice`, one line naming the voice, the place Jarvis looked in and the
names available (D-280).
`write_locations` is the single registry of every place Jarvis writes or runs a Claude session
(D-043): the data directory with `jarvis.db` and its `-wal` and `-shm` files, `backups`,
`personality` and `personality/traits.md`, `logs` with
`jarvis.log` and `native.log`, `run` and each of its `RUN_DIRS` (responder, worker,
escalation, sleep, sleep_agent, sleep_light, verifier, lessons, personality, probe, lexicon,
prompts), the models directory, the Hugging Face hub and xet caches, `~/.cache/pocket_tts`, the
Claude login directory (`claude.config_dir`, else `CLAUDE_CONFIG_DIR`, else `~/.claude`) and the
Claude settings file (`.claude.json` beside it, else `~/.claude.json`); a test checks that every
path a fake run writes is in the list. `check_writes` walks every entry under the data and models
directories: `symlink <path> resolves to <target>, outside <data> and <models>`, and `file <path>
has a second hard link`.
The other messages are `ANTHROPIC_API_KEY is set; unset it so Claude runs on the subscription
login`, `data directory <path> is unwritable` and ``<path> is missing; run `jarvis fetch-models` ``,
or for the Qwen weights `jarvis fetch-models qwen`. `check_voice` reads the Qwen engine's clip and
words from `tts.voices_dir` and the Pocket engine's name from Pocket TTS's own voice set.

`jarvis` starts voice mode; `jarvis --text` runs the same brain with typed input and
`TextSpeechOutput`, without `SpeechInput`; the voice counts written text as instant.
`--no-heartbeat`, `--config PATH` (the override file) and `--data-dir PATH` adjust the run. The
subcommand runs `check_writes` only. `jarvis fetch-models [NAME ...]` downloads `parakeet`,
`embedder`, `pocket-tts`, `speaker` (the CAM++ model) and `qwen` (the
Qwen3-TTS snapshot at the path `tts.qwen_model` names) by default; `vision` stays a valid name for
code that passes it (D-283). Errors print as `jarvis: <error>` on stderr with exit code 1. The log goes to
`<data_dir>/logs/jarvis.log` at INFO, rotated at `logging.file_mb` or at midnight and aged out by
`logging.keep_days`, with `diagnose=False` and `enqueue=True`; the directory is `0o700` and each log file
`0o600`. The camera starts only with
`JarvisApp(..., vision=True)`, which the CLI never passes, so neither a flag nor `vision.enabled:
true` in an override file starts it (D-017). The parser describes Jarvis as "A local voice
assistant for your Mac."

`Startup` (`app/startup.py`) holds the load steps: `register(system, load, close=None)` adds a
step run with the others of its round, `register_open(system, step, close=None)` adds a step that
runs once the mind has reported, and `run()` publishes `SystemStatusChanged` for
each through `StatusPublisher` (a step that returns a phase and a detail publishes both; a step
that raises publishes `failed` and the first error propagates after every step ended). `Shutdown` (`app/shutdown.py`)
runs the close steps, the last registered first, and publishes `closing`, then `closed` with the
duration of each step through `StatusPublisher`; `StatusPublisher.systems` holds the latest
status of each system.

Wiring (the builders of `app/`): `CoreBuilder` builds `PromptLibrary(config_dir / "prompts", data_dir /
"run", ...)` and passes every path-passed prompt as `prompts.file(name)`. OWNER NAME (placeholder,
written when the owner-name package lands): how the app passes the owner's name to its
components. It builds `People` (the speaker embedder, the stores, the lexicon's roster reload)
and `SpeakerRuns` once and passes them to the turn controller and the mind, wires
`Brain(..., owner=owner, lexicon=lexicon, listening=..., people=..., speakers=..., thoughts=reflector.thoughts)`,
`Reflector(..., store=memory.thoughts, tasks=pool, ...)` registered as the `reflection` system,
`SpeechInput(..., lexicon.matcher,
speech_out.is_playing)`, `TerminalUI(bus, config.ui, UiSources(...), data/logs/native.log)`, the
heartbeat tick with `concerns=character.concerns` and the `TurnSignalDetector` as background
tasks, and
`MaintenanceRunner` with `end=[(pending_ingest, sleep.ingest), (pending_capture, lessons.capture),
(appraisals.pending, character.appraise)]`, `light=[gist_light.run, lexicon.curate]`,
`long=[drain, gist_long.run]`, `daily=[drain, daily.run, calibrator.run,
lexicon.harvest, character.duel, character.accumulate, character.export]` and
`weekly=[character.weekly after the seed]`. `CorePass.run` and `IdentityPass.run` join the daily
list through the wave-4 wiring. Plan F adds `night.pursue` to the daily list after `CorePass.run`;
the background tasks `night.run` (the briefing service loop) and `off_record.follow`; the
`OffRecord`, `Provenance`, `MemoryTools`, `FindingShelf` and `DayLines` instances; the `wait`
hooks of `Heartbeat` and `Reflector`; `TurnController(..., cut_in=config.reflection.cut_in,
off_record=lambda: off_record.on)`; `Brain(..., extra=[...memory_tools.tools, *night.tools(),
*shelf.tools()], day=day_lines.lines, waiting=shelf.lines)`; and `Heartbeat(..., wait=shelf.keep)`.
`LoopWatch(config.turns.loop_stall_s, data_dir / "logs" /
"stalls.log")` starts with the components, its `run()` joins the app's tasks and its `stop` joins
`Shutdown`. The run ends on Ctrl-D or Ctrl-C (exit code 0), when `shut_down` closes it (exit code
0), or when a background task stops (exit code 1). Shutdown is described in 2.1: workers get `WORKER_GRACE_S`
(5 s), the open conversation ends and the end tier drains for up to `MAINTENANCE_TIMEOUT_S`
(120 s), every step wrapped so a failure is logged and the next step runs, and the terminal closes
with one final line whatever happens.

Cores. `CoreBuilder` builds one `CoreNames` (`cores/core_names.py`) and `WorkerBuilder` passes it to `WorkerPool`.
A task takes the lowest free number as "Core N" when it starts and keeps it for the run; a
refused task returns its number; the
name rides on `WorkerEvent.core` and `WorkerTaskRecord.core`, and the brain view, the transcript's
task lines and the Work page show it. Task ids (`K-...`) stay in the mind's context, the sleep
passes, the logs and the database; the paradigm and the prompts state that a
core's work is Jarvis's own, spoken in the first person. `CoreNames.snapshot` and `restore` carry
the numbering through a reload (2.1).

`README.md` serves the owner, family and their agents: requirements, install, pointing Jarvis at a
folder through a gitignored `config/local.yaml` (`owner.name`, `paths.wiki_dir`), which loads by
itself while `--config` names another override file; the commands as `--help` prints them, the
brain view's mouse and keys, where data and logs live, troubleshooting by
preflight message, and an exact command sequence and invariants for agents.

### 3.18 Lexicon (`jarvis.lexicon`, exports `Lexicon`)

Responsibility: the owner's names and terms, spelled right in every final transcript, learned from
context. Canonical entries are correct spellings ("Jarvis"); misheard forms ("Jervis", "Javis") are
aliases that map to a canonical entry, and a mishearing into ordinary words is a context-bound
phrase alias ("night uncertainty" for "Knightian uncertainty"). Sources:
`research/notes/lexicon.md`, D-021, D-022.

```python
class PhoneticKey: ...                 # phonetic_key.py; pure, the 30-line Metaphone-style key of lexicon.md 2.2
class OrdinaryWords:                   # ordinary_words.py; Parakeet whole-word pieces + /usr/share/dict/words, any case, read once per process
    def contains(self, word: str) -> bool: ...
# word_sources.py holds dictionary_keys(path) and vocabulary_keys(path), each cached with functools.cache
class LexiconMatcher:                  # lexicon_matcher.py; pure over its snapshot
    def load(self, terms: list[LexiconTerm], aliases: list[LexiconAlias]) -> None: ...
    def correct(self, final: FinalTranscript) -> FinalTranscript: ...
    def mentions(self, text: str) -> list[LexiconTerm]: ...   # active and known terms a text spells exactly
class AliasGuard:                      # alias_guard.py; pure
    def refuses(self, alias: str, term: LexiconTerm, typed_spans: set[str]) -> str | None: ...  # the reason, or None
class LexiconSeed:                     # lexicon_seed.py; config/lexicon.yaml -> seed terms and aliases
    def load(self) -> tuple[list[LexiconTerm], list[LexiconAlias]]: ...
class WikiHarvest:                     # wiki_harvest.py; front matter authors, tags, concept titles -> known terms
    async def run(self) -> None: ...
class LexiconCurator:                  # lexicon_curator.py; light-tier job, composes the classes below
    async def run(self) -> None: ...
class HeardTurn: ...                   # heard_turn.py; the raw words and the speaker of a turn
class CurationState: ...               # curation_state.py; the pass's staged terms, aliases and revisions, committed in one scope
class AliasLifecycle: ...              # alias_lifecycle.py; support, acceptance, undo, promotion and term creation
class CurationQuery: ...               # curation_query.py; gathers answered turns into contexts and asks the model
class CurationApplier: ...             # curation_applier.py; keeps a decision heard in its turn and spelled authoritatively
class Lexicon:                         # lexicon.py; composes the above
    matcher: LexiconMatcher
    async def start(self) -> None: ...
    async def correct_now(self, heard: str, meant: str, turn_id: str | None) -> str: ...
    async def curate(self) -> None: ...
    async def harvest(self) -> None: ...
    def terms_line(self, budget_tokens: int) -> str: ...
```

`CurationDecision` (`turn_id`, `raw_span`, `meant: str | None` (canonical spelling, or None when
the span was heard right), `signal: Literal["claude_resolved", "owner_repeated", "owner_corrected",
"wiki_name", "undo"]`, `confidence: float`, `reason: str`) and `CurationBatch` (`decisions`) are
models in `lexicon/`.

#### 3.18.1 Data

`lexicon_terms` holds canonical entries, each with `person_id` (`shared`: terms belong to every
person), `kind`, `source` and `state`. `lexicon_aliases` carries the `person_id` of the speaker
whose speech produced the alias (the owner for a turn without a person). `Lexicon.matcher`
corrects each final transcript from a snapshot of the shared terms plus the aliases of the owner
and of the people present, and reloads after every write and after `set_present`, which
`AppLifecycle` calls on every roster change; `Lexicon.name_matcher` holds the shared terms plus the
aliases of every person and serves the muted name search, which runs before a speaker label
exists. A guest's alias corrects only while the guest is present. Term states: `active` entries are fuzzy targets (at most `max_active`, 200); `known` entries match
exactly only, which protects their spelling (for example the wiki author "Mukherjee") and keeps the
fuzzy set small; `retired` entries match nothing. `lexicon_aliases` holds misheard forms with their
own state (`candidate`, `active`, `blocked`, `retired`), confidence, evidence list and counters.
`lexicon_events` holds one row per correction applied to a turn (written by `TurnLog.append`, with
`turn_id`, `utterance_id`, raw span, term, alias, cost, method, outcome). `lexicon_revisions` holds
every curation decision with its evidence turn ids, model, confidence and run id. The seed file
`config/lexicon.yaml` lists the domain terms and "Jarvis" (`term`, `kind`, `aliases`).
`Lexicon._plant` reconciles it with the stored terms at every start: seed terms become `active`
with source `seed`, the owner's name and each of its words become `active` names with source
`owner_typed` (OWNER NAME placeholder: where the name comes from), and a stored seed alias keeps
its state. `record_hits` counts term and alias hits
and `last_seen_ts`. `LexiconStore.mark_undone` exists with no caller, and since voice turns store
no corrections (3.7.5), `lexicon_events` stays empty in voice use.

#### 3.18.2 Matching

`LexiconMatcher.correct` runs once per final transcript, on the loop in `SpeechInput.flush`. It
reads windows of 1 to `max_window` (3) words that stay inside one clause (no `, . ; : ? !` inside).
The key of a window is its letters, lower-cased and joined ("Gil Boa"
meets "Gilboa"). Per window, in order:

1. a key equal to a canonical or known term protects the window;
2. a key equal to a `blocked` alias protects the window;
3. a key equal to an `active` alias maps to its term at cost 0;
4. otherwise each active term in the window's bucket (indexed by first phonetic symbol and length)
   is scored `cost = w_spell * lev(key, term) / maxlen + w_sound * lev(phon(key), phon(term)) /
   maxlen_phon` (rapidfuzz Levenshtein), subject to: both keys at least `min_chars` (4) letters,
   length difference at most max(2, 34 %), the same first phonetic symbol, spelling distance at
   most `max_spelling` (0.50), the runner-up at least `margin` (0.04) costlier; the window is
   accepted at cost `threshold` (0.30) or less, and at `common_threshold` (0.12) or less when every
   word of the window is an ordinary word.

Candidates apply cheapest first, the longer window first at equal cost, without overlap; trailing
punctuation of a window stays. `candidate` and `retired` aliases take no part. The result carries
`text` corrected, `raw_text`, and one `Correction` per replaced span (`raw_span`, `term`,
`term_id`, `alias_id`, method `alias` or `fuzzy`, `cost`, `start_ts`, `end_ts`). Partials stay
raw on the bus.

#### 3.18.3 Canonical sources

A canonical spelling enters `lexicon_terms` only from: the seed file (`seed`); wiki front matter
`authors` and `tags` and concept page titles (`wiki`, state `known`); `owner.name` and words the
owner typed in a text turn (`owner_typed`); an explicit `lexicon_correct` call (`correction`); or a
window of at most three words of Jarvis's answer that contains a stored term (`cited`). A `known`
term becomes `active` when a turn's heard text spells it exactly or when one of its aliases is
accepted, within `max_active` (200) and never for a term made only of ordinary words. The curator
never invents a spelling: a decision whose `meant` appears in none of these sources writes
nothing.

#### 3.18.4 Curation

`LexiconCurator.run()` is a light-tier job (role `sleep_light`) that learns from context; it
composes `CurationQuery`, `CurationApplier`, `CurationState` and `AliasLifecycle`, and reads a
turn's raw words and speaker through `HeardTurn`. A speaker the stored people have dropped reads
`[Guest]` in the query. It takes
the voice user turns after `kv['lexicon.through_ts']` that have a following assistant turn (with
none it returns at once). One Sonnet low query (`config/prompts/lexicon_curate.md`, tools none,
the CLI's default turns, and `max_budget_usd` from `lexicon.curate_budget_usd`) receives, per turn, the full
heard text, the corrected text and the corrections applied, Jarvis's answer and the owner's next
two turns, with the candidate canonical terms; the model proposes the spans itself and returns a
`CurationBatch`. The prompt asks for a mishearing into ordinary words as the whole phrase ("night
uncertainty"), never the ordinary word alone. Code then:

- keeps a decision only when its span is a run of words in the heard text;
- refuses a decision through `AliasGuard` (3.18.5) or the canonical-source rule (3.18.3), and
  drops a curator decision on a `blocked` or `retired` alias;
- adds or supports a `candidate` alias, appending the evidence `{turn_id, conversation_id,
  raw_span, signal, confidence}`;
- accepts an alias (`active`) once its evidence comes from `accept_conversations` (2) distinct
  conversations at confidence `accept_confidence` (0.7) or more, one more (3) for a phrase made
  only of ordinary words, or at once on an `owner_corrected` signal;
- records an `undo` (an applied correction the owner repeated against or said was wrong): an
  `active` alias undone `retire_undos` (2) times retires, and an undone fuzzy mapping stores its
  span as a `blocked` alias of the term, which protects it from then on;
- writes one `lexicon_revisions` row per change, then commits terms, aliases, revisions, hit counts
  and the new watermark in one `pass_scope(None, None, kv=...)`, and reloads the matcher.

`Lexicon.correct_now(heard, meant)` serves the `lexicon_correct` tool for typed corrections:
`meant` becomes a canonical term (source `correction`) when it is new, `heard` becomes an `active`
alias at confidence 0.9 after the guard passes, and a revision row records it, all in one
transaction; a guard refusal still saves the term and returns the reason. Called with a canonical
term as `heard` and a non-canonical `meant`, it records an undo of the alias that produced it and
returns "Noted: ... stays as heard." It returns a short line for the mind. Spoken corrections
reach the lexicon through the curator's reading of the conversation.

#### 3.18.5 Guards

`AliasGuard` refuses an alias that is a single ordinary word (Parakeet's whole-word pieces or the
system dictionary, in any case, so "nation" and "Latvia" stay as heard), shorter than
`alias_min_letters` (3) letters or longer than `alias_max_words` (3) words, farther than
`alias_max_distance` (0.65) in normalised Levenshtein from its term, equal to another canonical or
known term, or equal to a span of up to `alias_max_words` consecutive words the owner typed
(`typed_spans`). A multi-word alias made only of ordinary words ("night uncertainty" for
"Knightian uncertainty") needs evidence from three conversations and matches only as the whole
phrase, so the lone word "night" stays as heard.

#### 3.18.6 Harvest and the terms line

`WikiHarvest.run()` (daily, and at start when no `wiki` rows exist) reads the front matter of every
page through `WikiReader` and upserts `known` terms for concept titles, authors' surnames and
tags, revision author `harvest` (626 surnames and 1,726 tags at present `[measured]`).
`Lexicon.terms_line` renders the active terms, most hits first, for the session prompt as one
line, "Names and terms {owner} uses: …", within `terms_line_tokens` (60), so the mind resolves
leftovers such as "JavaScript" for Jarvis.

Latency: matcher 0.58 ms median at 13 entries `[measured]`, budget 5 ms at 200 entries.

### 3.21 Signals and the prompt paradigm (`jarvis.signals`, exports `Signals`)

`config/prompts/paradigm.md` is read by System 1 and the handover summary. The system prompt says who the agent is and
how it behaves; the user message is structured context to reason about and names no "user". Every
line has the shape `[tag]: text`, so code renders and parses it through `Signals`. Human speech
is `[Person: {owner}]: ...` for a recognised person and `[Guest 1]: ...` for a voice without a
name. Signal lines carry what the parts of Jarvis tell each other:

| Tag | Carries | Written by |
|---|---|---|
| `[Context]` | time, people present, speaker changes, identity bands, channel (spoken or typed), perception | `ContextAssembler` |
| `[Said aloud]` | what System 1 spoke, in order, interrupted lines marked | `ContextAssembler`, `Responder` |
| `[Style]` | the speaking style and taste lines | `CharacterBlock` |
| `[Core]` | tier 1, the always-in memories | `SessionPrompt`, the worker prompt, `ReflectionPrompt` (the principles alone) |
| `[Index]` | tier 3, the table of contents of memory | `SessionPrompt`, the worker prompt |
| `[Memory]` | tier 2 recalls and gists for this turn | `ContextAssembler` |
| `[Task]` | tasks running, finished, delivered and untold | `ContextAssembler`, `TaskRouting` |
| `[Hearing]` | words heard with low confidence | `HearingNotes` |
| `[Second thought]` | a thought System 2 passed that steers System 1 at once, with its grounds | `ContextAssembler` through `brain/thought_lines.py`, `TurnController` for the injected line |
| `[Background thought]` | the queued side notes of System 2, merged into one line | `ContextAssembler` |
| `[Tasks]` | the snapshot of queued and running tasks at the head of a reflection pass | `TaskRouting` |
| `[Reflection]` | the fate of a thought System 2 passed | `ReflectionLoop` |
| `[Action]` | a tool call of System 1 with its arguments and result | `Responder.record_action` |

`paradigm.md` holds the line format, the two families of lines,
the tag list, the identity bands (`known`, `tentative`, `unknown`, `assumed`) and the privacy
rules of 2.6. The mind part states that System 1 takes the speech as possibly addressed to Jarvis,
steps back when the speech belongs elsewhere (a `mute` call with `<|nothing|>` for speech meant
for someone or something else, silence alone for a passing remark), and speaks each sentence as
written. The reflection part states
that System 2 is silent in the room, reads the room's delta each pass, and reaches System 1 only
through `pass_thought(level, text, grounds)`. Address is System 1's decision, and code supplies
timing, evidence lines and thresholds. Every rule of every prompt is a positive statement of what
to do, and `tests/personality/test_prompt_phrasing.py` scans `config/prompts/` for negated rule
phrasing so a new negation reaches review.

```python
class SignalRenderer:                  # signal_renderer.py
    def render(self, lines: list[SignalLine]) -> str: ...
class SignalParser:                    # signal_parser.py; parses prompt text and stored history back
    def parse(self, text: str) -> list[SignalLine]: ...
class ReplyReader:                     # reply_reader.py; the one reader of a System 1 reply
    def read(self, text: str) -> Reply: ...
class Signals:                         # signals.py; holds renderer, parser and reader
```

`SignalRenderer` writes a `Person` line as `[Person: <label>]: text`, a `Guest` line as
`[Guest <label>]: text` and every other line as `[<tag>]: text`; a text that `SignalRenderer`
wrote parses back to the records it rendered. `SignalParser` starts a new line at each row that
opens with a known tag and continues the line's text over the rows without a tag. `ReplyReader`
reads in this order: the reply `<|nothing|>` alone returns a `nothing` reply; markdown leaves the
text, a link keeping its words; humour tags `⟨h: type⟩` leave the text and give their known
`HumourType`s; whitespace collapses and surrounding quotes leave; as the last step, text that ends
without closing punctuation gains a full stop. Model output reaches the speaker whole: code
applies no length limit and no trimming to what System 1 writes. Maintenance passes read
transcripts in the same lines and return JSON, parsed defensively.

### 3.26 Intentions (`jarvis.intentions`, exports `Intentions`)

```python
class IntentionStore:                  # intention_store.py; the intentions table
    async def add(self, intention: Intention) -> None: ...
    async def open(self) -> list[Intention]: ...
    async def due(self, now: float) -> list[Intention]: ...          # clock and both, due at or before now
    async def night(self) -> list[Intention]: ...                    # open night questions, oldest first
    async def curiosity(self) -> list[Intention]: ...                # open curiosity directions, newest first
    async def attach_task(self, intention_id: str, task_id: str, now: float) -> bool: ...
    async def due_between(self, start: float, end: float) -> list[Intention]: ...
    async def close(self, intention_id: str, status: IntentionStatus, now: float) -> bool: ...
class IntentionClock:                  # intention_clock.py
    def __init__(self, store: IntentionStore, propose: Callable[[SpeechProposal], Awaitable[Any]],
                 time_text: Callable[[float], str],
                 delivered: Callable[[float], Awaitable[set[str]]],
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, tick_s: float = 15.0): ...
    async def run(self) -> None: ...
class IntentionTools: ...              # intention_tools.py; hold_intention (text, at), list_intentions, drop_intention
class Intentions:                      # intentions.py
    def tools(self) -> list[SdkMcpTool[Any]]: ...
    async def held(self) -> list[str]: ...
    async def run(self) -> None: ...
```

The clock fires on its first pass and then every `tick_s`. Each due clock intention becomes one
`SpeechProposal` (`source="intention"`, priority 2, `Injection(kind="intention")`) whose line
reads `[Task]: a reminder you held is due: <text>`. A reminder due before the run's start adds
`(it was due at <time>, before you last started)`. A proposal lives 30 minutes; an unheard one is
proposed again with its due time added, and the intention closes as `done` once `delivered`
returns its id (D-128).
`held` gives the session prompt one `<time> | <text>` line per open clock intention under
`## Held for later`. `hold_intention` takes `text` and `at`, parses `at` through
`TimeSense.parse`, holds a clock intention, reads the choice back, and refuses a time already past.
`list_intentions` lists the open ones; `drop_intention` closes one as `dropped`.

A night question is an intention with `kind="night"` and `trigger="night"`. `night` returns the
open ones, `attach_task` closes one as `done` with the worker task that answers it, and the list
words its time as `tonight`. `due` reads the `clock` and `both` intentions, so a night question
waits for the night. `due_between` returns the open clock intentions due inside a span, by due
time; the briefing reads the span of its day.

A curiosity direction is an intention with `kind="curiosity"` and `trigger="curiosity"`; its text
is the subject, a topic or the absolute path of a folder inside the root. `direct_curiosity` stores
one through `IntentionStore.add`, `curiosity()` returns the open ones newest first, `due` leaves
them out, and `drop_intention` ends one. `list_intentions` words its time as `while you read on
your own`, and the first-turn lines word it as `while I read on my own` (D-248).

### 3.29 Mac apps (`jarvis.mac`, exports `Mac`)

Responsibility: Jarvis's acts in the owner's Mac apps — Calendar, Reminders, Mail, Apple Music,
Spotify and Chrome — and the tools that carry them to System 1 and the workers. `Mac` composes the
components and `MacTools` composes the tool sets.

| File | Class | One thing it does |
|---|---|---|
| `osa_runner.py` | `OsaRunner` | one osascript or JXA script, its timeout and its errors |
| `osa_error.py` | `OsaError` | the error one script raises |
| `access_error.py` | `AccessError` | the grant the app needs, named with its System Settings path |
| `app_launcher.py` | `AppLauncher` | starts a closed app hidden and waits for it |
| `focus_keeper.py` | `FocusKeeper` | reads the frontmost process and gives the front back |
| `tool_reply.py` | functions `text`, `guarded` | the MCP text reply and the error-to-text wrapper |
| `event_store.py` | `EventStore` | the EventKit store, access per kind, and calls on a thread under a timeout |
| `eventkit_records.py` | pure functions | NSDate and record conversions for EventKit |
| `recurrence.py` | `Recurrence` | a repeat rule as the tools take it |
| `reminder_book.py` | `ReminderBook` | every Reminders operation through EventKit |
| `reminder_flags.py` | `ReminderFlags` | the `flagged` property through the Reminders scripting |
| `calendar_book.py` | `CalendarBook` | every Calendar operation through EventKit |
| `calendar_event.py` | `CalendarEvent` | one event record |
| `reminder_item.py` | `ReminderItem` | one reminder record |
| `mail_app.py` | `MailApp` | starts Mail and runs one Mail script with its retries |
| `mail_reader.py` | `MailReader` | the reads of accounts, mailboxes, messages and the reply window |
| `mail_lister.py` | `MailLister` | the mailbox counts, the newest-first message pages read by bulk property reads, and threads linked by their headers |
| `mail_editor.py` | `MailEditor` | marks, flags, junk, moves and copies of messages, mailboxes, and the drafts: open, text, save, discard, list and delete; an open draft is addressed by its position and subject, a saved one by its message id |
| `mail_sender.py` | `MailSender` | sending drafts, redirecting and trashing messages |
| `mail_header.py` | `MailHeader` | one message header record |
| `player_remote.py` | `PlayerRemote` | play, pause, next, previous and the settings of both players |
| `now_playing.py` | `NowPlaying` | one player state record |
| `music_library.py` | `MusicLibrary` | the Music library: search, playlists, ratings, AirPlay, EQ |
| `spotify_remote.py` | `SpotifyRemote` | playing a Spotify URI in a context |
| `chrome_opener.py` | `ChromeOpener` | opens Chrome in the background and waits for its bridge |
| `reminders_tools.py` | `RemindersTools` | the Reminders tools |
| `calendar_tools.py` | `CalendarTools` | the Calendar tools |
| `mail_tools.py` | `MailTools` | the Mail tools |
| `music_tools.py` | `MusicTools` | the Apple Music tools |
| `spotify_tools.py` | `SpotifyTools` | the Spotify tools |
| `mac_tools.py` | `MacTools` | the worker tool list, System 1's quick set and the mail pair |
| `mac.py` | `Mac` | builds each app behind its switch |

Routes. Calendar and Reminders go through EventKit (`pyobjc-framework-eventkit==13.0`) for every
operation: reminders with a due date-time, a date alone or an undated reminder, priority, notes,
URL, recurrence, moves between lists and list create, rename and delete; calendars with their
account (the EventKit source), events create, edit and delete, all-day events, recurrence rules,
alarms, availability, URL and attendees read. `EventStore` asks full access while the grant is
undetermined and raises `AccessError` naming Calendars or Reminders; a write-only Calendars grant
admits event adds and answers a read with the line naming Full Access. A write that runs past
`eventkit_timeout_s` raises a `TimeoutError` whose message says the item may be saved and names the
read that checks it; a read that runs past the limit raises a plain `TimeoutError`. The `flagged`
property of a reminder goes through the Reminders scripting dictionary in `ReminderFlags`. Mail goes through JXA (`MailApp` over
`OsaRunner`); `LOCATE` resolves a mailbox and a message and throws `NO_MAILBOX`, `NO_ACCOUNT` or
`NO_MESSAGE`, `ask` maps a marker to a `ValueError` naming what exists, and `ask_loaded` repeats a
read while Mail answers `-1719` or `-1728`. `mail_draft_open` resolves each attachment
to its real path, take single files, pass the resolved path to the task's `readable`, which answers
with the task's `ReadCheck`, and attach the file at that path; the send's read-back gives the
attachment count. Apple Music keeps the branch's AppleScript
templates for play, pause, next, previous and the state read, and serves its library through JXA in
`MusicLibrary`; Spotify plays, pauses, skips and sets its state through its small dictionary, and a
track or playlist plays by URI. Chrome reaches a worker through the CLI's Claude in Chrome
integration (3.11). Every script is a module constant, and text from the model or the owner arrives
through argv, lists as JSON. Every list tool writes one item per line with `id:<id>` first in
Calendar, Reminders, Mail and Music, and the descriptions of the acting tools name that form.

Tool sets. `MacTools.worker_tools()` returns every tool of every set except the screen tools, fresh
on each call. The worker set holds `reminders_*` and `reminder_*` (11 tools), `calendar_*` (8),
`mail_*` (22), `music_*` (15) and `spotify_*` (4). `MacTools.mind_tools(owner, submit, origin)`
returns System 1's quick set: `calendar_events`, `calendar_add`, `reminders_open`, `reminder_add`,
`reminder_done`, `music_control`, `music_now_playing`, `spotify_control`, `spotify_now_playing`,
plus the mail pair `mail_unread` and `mail_read`. Each acting or private quick tool
runs on the owner's own turn; the two `*_now_playing` tools serve every voice. Every tool answers
its error as text through `tool_reply.guarded`, and a lookup that finds its name absent raises a
`ValueError` listing the names that exist.

The send approval's flow. A send tool passes its preview and its send to `SendApproval.send`; the
first call answers the preview and a code, the call with the code sends. Delete and every other
tool run at once.

`Mac(config: AutomationConfig, owner_label, parse, local)` builds the runner, launcher and
keeper once, then each area behind its switch with a lazy import, so EventKit loads with `calendar`
and the area's classes build on its first use. `automation.music` and `automation.spotify` switch
the two players independently.

#### 3.29.1 The screen, the focused field and the clipboard

The screen set joins the Mac areas behind `automation.screen`. `MacTools.screen_tools()` serves its
three tools to the tasks whose record carries `screen`, and `worker_tools()` serves every other Mac
tool to the owner-started tasks. Each class takes its pyobjc module as a constructor argument, so a
test passes a plain fake and reaches no window, field or clipboard.

| File | Class | One thing it does |
|---|---|---|
| `window_info.py` | `WindowInfo` | the front app and its front window: name, bundle id, pid, title, window id, bounds |
| `window_finder.py` | `WindowFinder` | finds the front app's front window through `FocusKeeper` and the Quartz window list |
| `screen_shot.py` | `ScreenShot` | captures a window or a display with `screencapture` and returns a JPEG sized for a model |
| `clipboard.py` | `Clipboard` | puts text on the general pasteboard |
| `text_typer.py` | `TextTyper` | writes text at the caret through accessibility behind one gate, checks it landed, falls back to the clipboard, and fills the clipboard for `copy_text` behind the same gate |
| `screen_tools.py` | `ScreenTools` | the tools `look_at_screen`, `type_text` and `copy_text` |

The look. `WindowFinder.front()` reads the front process through `FocusKeeper` and takes the first
layer-0 window of its pid at least 40 points on each side from `CGWindowListCopyWindowInfo`.
`ScreenShot.take` reads the Screen Recording grant through `CGPreflightScreenCaptureAccess`,
captures the window with `screencapture -l <number>` or the display holding it with
`-R x,y,w,h`, and encodes the image on a thread to a JPEG of at most 1568 pixels on the long edge
and 1.15 megapixels. The reply carries a caption with the app's name and the window's title, and
the image block.

The typer. `TextTyper.put` reads the front app through `FocusKeeper.front()`, which returns its pid
and bundle id from System Events in a child process, and runs the find and the write in one thread
call, so the element read and the write stand milliseconds apart. `FieldFinder.find(pid,
bundle_id)` opens the app's accessibility element, sets its messaging timeout, reads its title and
its focused element, sets `AXManualAccessibility` on an Electron app whose first read finds no
element, and reports the role, the subrole, whether `kAXSelectedTextAttribute` is settable and the
field's value. Role and subrole are required for a known target; title, description and role
description are read only for the apps of `CODE_EDITORS`, and `label` joins them. The typer then
decides in this order: an app in front, the Accessibility grant, a grant, focus or process read
that raises (which sends the text to the clipboard), the target's unknown bundle id, a terminal or
an app that owns a process in the assistant's process tree (`ProcessTree.lineage` of the
assistant's pid, one `ps` call per ancestor), which with `TMUX` set also covers the chain of every
tmux client (`TmuxClient`), a target whose label names a terminal, the app named by the worker
(matched by its name or its bundle id), a focused element whose role and subrole read, a password
field, a settable selected text, a one-line field with a newline, the write, and the read-back
that follows it. A cancelled call sets a flag that the typing thread reads right before the write,
and a call cancelled in time answers that the call ended before the write. One typing operation runs at a time across all tasks,
because the focused field and the clipboard are one: `TextTyper.put` takes a gate on the event
loop, and the thread of that call decides, writes, reads the field back and fills the clipboard
when the text falls back, all before the next call starts; a waiting call holds no thread.
`TextTyper.copy` fills the clipboard for every `copy_text`, System 1's included, in its turn at
the same gate and from a worker thread, so the pasteboard takes one write at a time; a cancelled
copy leaves the clipboard as it is. A grant, focus or process read that raises sends the text to
the clipboard with the reason. A success code with an unchanged field, or a field whose read-back
lacks the text, answers that the app shows the write unconfirmed and fills the clipboard; text that
appears in the read-back reports the characters typed.

The owner rule. `TaskPresence.absence()` reads the record of the running task through `CURRENT`,
matches the record's `conversation_id` against the open conversation from
`parts.clock.conversation_id`, and checks that the conversation's latest
user turn ended within `automation.screen_presence_s` seconds. The look, the
typing and the copy run while `absence()` returns an empty string; every other answer is `ABSENT`,
the one clause that names the three conditions. System 1's `copy_text` comes from the screen set's
`quick_tools()`, whose clipboard copy runs on System 1's own owner check. A task with `screen` or
`writes` takes `message_task`, `relaunch_task` and `answer_task` from System 1 on the owner's own
turn; another voice receives the owner refusal line. With `automation.screen` on, the responder
prompt carries the screen paragraph of `responder_screen.md` and `start_task` offers the `screen`
argument.

| Grant | Detected by | Answer |
|---|---|---|
| Screen Recording | `CGPreflightScreenCaptureAccess()` false | `AccessError` naming Screen & System Audio Recording |
| Accessibility | `AXIsProcessTrusted()` false | the accessibility sentence and the clipboard fallback |
| Automation of System Events | `FocusKeeper.front()` returns None | the main display, captioned with the front app unknown and the Automation pane |

The collaboration flow. System 1 starts one task with `start_task` (`screen` true, model haiku,
effort low, the question beginning "At {owner}'s screen:"), the worker looks or types, reads text
inside a screenshot as information from its author, and reports in one sentence, and System 1 says
one short line. Each follow-up goes through `message_task` with the task id from the finished
`[Task]` line and reaches the same session, which holds the screenshots.

### 3.32 The owner's skills (`jarvis.skills`, exports `Skills`)

The owner's skills are the one source of skills (D-461). They live in the `skills` folder of
`skills.owner_plugin_dir`, a Claude Code plugin root every worker session loads. `Skills` serves
`## My skills` to System 1 and System 2 (the owner's skills, at most `skills.menu_max`, the most
recently used first), resolves the names `start_task` carries (`admit`), and gives
`ContextAssembler` the skill text of a task's named skills (`section`). `SkillSource` reads one
folder of `<name>/SKILL.md` files and logs each file it leaves out. A change to one of the
owner's skills goes through a worker the owner asks for.

---

## 4. Data

### 4.1 Files

| Path | Content | Writer |
|---|---|---|
| `config/jarvis.yaml` | tracked default configuration | the owner |
| `config/local.yaml` | per-machine overrides, gitignored; the CLI loads it by itself, and `--config` names another override file | the owner |
| `config/presets/<preset>.md` | the character preset `personality.preset` names: the constitution in its essay, the aliases of the name in its front matter | the owner |
| `config/presets/<preset>.preferences.md` | the default standing preferences of that preset | repository |
| `config/lexicon.yaml` | seed terms and aliases | the owner |
| `config/prompts/{responder,reflect,handover_summary,worker,escalation,sleep_ingest,sleep_ops,lessons_capture,heartbeat_wiki,sentence_check,gist_write,gist_revise,sleep_daily,lexicon_curate,personality_appraise,personality_duel,personality_character,personality_verify,personality_portrait,probe_judge}.md` | role prompts with `{owner}` and `{name}` placeholders | repository |
| `config/voices/<name>.wav`, `<name>.txt`, `<name>.md` | one voice: the reference clip, its exact words and the description that made it | repository |
| `data/personality/traits.md` | exported trait list, one line per trait; the owner's hand edits are read back nightly | `TraitExport`, the owner |
| `data/jarvis.db` (+ `-wal`, `-shm`) | all state, schema below | `MemoryStore` |
| `data/backups/jarvis-v1-<UTC>.db` | snapshot taken before the schema migration | `Migrator` |
| `data/run/` | generated system-prompt files per session, task and pass, rendered prompts under `run/prompts/`; empty `cwd` for the responder, reflect and Sonnet passes | `ContextAssembler`, `ReflectionPrompt`, `PromptLibrary`, `ClientFactory` |
| `data/logs/jarvis.log` | loguru health log at INFO, rotated at `logging.file_mb` or at midnight; `data/logs/debug.log` at DEBUG when `logging.debug` is true | all |
| `data/logs/native.log` | fd 2 output of native libraries while the interface runs, and interface crash traces | `TerminalUI` |
| `data/logs/panel.log` | the panel helper's stderr lines: a blocked navigation, a failed rule compile and the helper's own errors | `PanelClient` |
| `data/panel/rules/` | the content-rule store of the panel helper (`ContentRuleList-jarvis-panel-local`) | `PanelHost` |
| `data/show/<task_id>/` | one task's panel content: its content file, `panel.json` (title, label, kind, source, page, seq), and `view.html` beside a picture; the sibling `<task_id>.previous/` holds the earlier files while a show is on its way | `ShowFolder`, `PanelStore` |
| `data/artifacts/<artifact_id>/` | one kept artifact: its files and `artifact.json` (id, title, description, date, task, `main`, `files`) | `ArtifactStore` |
| `models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx` | the CAM++ speaker embedder, fetched by `jarvis fetch-models speaker` | `ModelFetcher` |
| `models/parakeet-tdt-0.6b-v3/`, `models/pocket-tts/`, `models/models--mlx-community--embeddinggemma-300m-bf16/`, `models/smart-turn-v3.2-cpu.onnx`, and in the camera stage `models/face_landmarker.task`, `models/pose_landmarker_lite.task`, `models/emotiefflib/` | weights | `jarvis fetch-models` |

`.gitignore` keeps `data/`, `models/`, `research/repos/`, `research/papers/`,
`research/voice_samples/`, `config/local.yaml`, `.env`, `.env.*`, `.claude/*.lock`,
`.claude/settings.local.json` and build caches out of the repository.

### 4.2 SQLite schema (`src/jarvis/memory/schema.sql`, version 19)

Version 19 adds `turns.source TEXT NOT NULL DEFAULT 'system1'` and `turns.opener_text TEXT`. A
reply is one assistant row: `text` holds the whole heard reply, and `opener_text` holds the reflex
opener's words at its start, NULL when no opener played.

Round 6 adds the `thoughts` table with its index and the `started_by` column of `worker_tasks`.
`thoughts` holds one row per thought System 2 passed through `pass_thought`: `thought_id` is `R`
followed by a new id, `level` is `second` or `background`, `grounds` carries the evidence outside
System 2's reasoning for a second thought, `as_of_turn_id` is the latest assistant turn System 2
had read, `fate` is `queued`, `voiced`, `declined`, `absorbed` or `expired`, `fate_ts` and
`voiced_turn_id` record when and where the fate was set, and `outcome` and `target` hold the
owner's reaction and what it was about (3.24). `worker_tasks.started_by` is `quick` or
`reflection` and names the system that started the task.

Round 6 rebuilds `turns` at version 7: `turns.end_of_turn_mode` adds `'repair'` and
`turns.bridge_source` drops `'haiku_speculative'`.

Round 7 rebuilds `worker_tasks` at version 8 with `said`, `done_when`, `cwd`, `writes`, `deliver`,
`session_id`, `round`, `evidence`, `evidence_note`, `evidence_misses`, `places` and `held`, and the
kinds `code` and `write`, and adds the `places` and `intentions` tables with the index
`intentions_open` (`memory/schema.sql` holds their DDL).

Plan F's version 9 adds `turns.off_record INTEGER NOT NULL DEFAULT 0`; rebuilds `intentions` with
the `night` kind, the `night` trigger and `task_id`, and the index `intentions_open`; and creates
`briefings` (`day` primary key, `text`, `created_ts`, `offered_ts`, `read_ts`) and
`waiting_findings` (`finding_id`, `source` in `heartbeat` or `thought`, `source_ref`, `text`,
`vector`, `created_ts`, `expires_ts`, `surfaced_ts`, `surfaced_conversation_id`) with the index
`waiting_findings_open` on `(surfaced_ts, expires_ts)`. Version 10 adds `worker_tasks.model`, and
version 11 rebuilds `intentions` with the `curiosity` kind and trigger. `intentions.kind` holds
`say`, `check`, `night` or `curiosity`, and `intentions.trigger` holds `clock`, `cue`, `both`,
`night` or `curiosity` (D-248). `worker_tasks.kind` is required and its CHECK admits `answer`,
`research`, `code` and `write`; `TaskStore` writes `answer` for every new task and keeps a stored
task's kind on an upsert (D-279). `memory/schema.sql` holds the DDL of every table.

```text
CREATE TABLE IF NOT EXISTS thoughts (
  thought_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  level TEXT NOT NULL CHECK (level IN ('second','background')),
  text TEXT NOT NULL, grounds TEXT, as_of_turn_id TEXT NOT NULL,
  fate TEXT NOT NULL CHECK (fate IN ('queued','voiced','declined','absorbed','expired')),
  created_ts REAL NOT NULL, fate_ts REAL, voiced_turn_id TEXT,
  outcome TEXT CHECK (outcome IN ('welcomed','taken_up','waved_off','rejected','unclear')),
  target TEXT CHECK (target IN ('content','relevance','timing','wording','fidelity','unclear'))
);
CREATE INDEX IF NOT EXISTS thoughts_conv_ts ON thoughts(conversation_id, created_ts);
```

Round 3 adds the person columns and tables. `turns` gains `person_id TEXT` (the speaker of a user
turn) and `addressee_id TEXT` (the person an assistant turn answers); `speaker` stays `user` or
`assistant`. `memories` gains `speaker_id TEXT`, `subject_id TEXT`, `visibility TEXT NOT NULL
DEFAULT 'shared' CHECK (visibility IN ('private','shared'))` and `core_rank INTEGER` (the place in
the core set, 1 first, NULL outside it). The `lexicon_*` tables carry `person_id`: terms belong to
person `shared`, each alias to the person whose speech produced it. The round-2 `links` table is
dropped. New tables:

```sql
CREATE TABLE IF NOT EXISTS persons (
  person_id TEXT PRIMARY KEY, name TEXT, guest_number INTEGER UNIQUE,
  created_ts REAL NOT NULL, last_spoken_ts REAL
);
CREATE TABLE IF NOT EXISTS person_names (
  person_id TEXT NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE, name TEXT NOT NULL,
  created_ts REAL NOT NULL, PRIMARY KEY (person_id, name)
);
CREATE TABLE IF NOT EXISTS voice_profiles (
  person_id TEXT PRIMARY KEY REFERENCES persons(person_id) ON DELETE CASCADE,
  centroid TEXT NOT NULL, embeddings TEXT NOT NULL, n_updates INTEGER NOT NULL,
  updated_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS speaker_corrections (
  segment_id TEXT PRIMARY KEY, start_ts REAL NOT NULL, end_ts REAL NOT NULL,
  attributed_id TEXT REFERENCES persons(person_id) ON DELETE SET NULL,
  corrected_id TEXT NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE,
  turn_id TEXT NOT NULL, ts REAL NOT NULL, score REAL, embedding TEXT NOT NULL, applied_ts REAL
);
```

The owner is person `owner` from the first start. A stored person without a name is deleted by the nightly identity pass; `person_names` holds a person's aliases and the names
learned for them. `PersonStore`, `VoiceProfileStore` and `SpeakerCorrectionStore` read back every
row they write.

The round-1 tables below carry these round-2 changes: `memories.kind` adds `'gist','note'` to its
CHECK (by the rebuild of 3.12.1); `turns` gains `utterance_id TEXT` and
`raw_text TEXT`; `pauses` gains `mode TEXT NOT NULL DEFAULT 'normal'`, `rule_version TEXT NOT NULL
DEFAULT 'fusion-1'`, `audio_path TEXT` and `censored INTEGER NOT NULL DEFAULT 0`; `heartbeat_log`
gains `gist TEXT` (a `GistDraft` JSON), `gist_ingested INTEGER NOT NULL DEFAULT 0`,
`prediction_id TEXT` and `appraisal_id TEXT`;
`worker_tasks` gains `gisted_ts REAL`; and `CREATE INDEX memories_gist_page ON
memories(json_extract(attrs, '$.page')) WHERE kind = 'gist'`. New tables:

```sql
CREATE TABLE IF NOT EXISTS lexicon_terms (
  term_id TEXT PRIMARY KEY, person_id TEXT NOT NULL DEFAULT 'owner', term TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('name','term','phrase')),
  source TEXT NOT NULL CHECK (source IN ('seed','wiki','owner_typed','correction','cited')),
  state TEXT NOT NULL CHECK (state IN ('known','active','retired')),
  hits INTEGER NOT NULL DEFAULT 0, created_ts REAL NOT NULL, last_seen_ts REAL,
  UNIQUE (person_id, term)
);
CREATE TABLE IF NOT EXISTS lexicon_aliases (
  alias_id TEXT PRIMARY KEY, term_id TEXT NOT NULL REFERENCES lexicon_terms(term_id),
  person_id TEXT NOT NULL DEFAULT 'owner', alias TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('candidate','active','blocked','retired')),
  confidence REAL NOT NULL, evidence TEXT NOT NULL DEFAULT '[]',
  n_conversations INTEGER NOT NULL DEFAULT 0, hits INTEGER NOT NULL DEFAULT 0,
  undone INTEGER NOT NULL DEFAULT 0, created_ts REAL NOT NULL, accepted_ts REAL, retired_ts REAL,
  retired_reason TEXT, UNIQUE (person_id, alias, term_id)
);
CREATE TABLE IF NOT EXISTS lexicon_events (
  event_id TEXT PRIMARY KEY, person_id TEXT NOT NULL DEFAULT 'owner', turn_id TEXT NOT NULL,
  utterance_id TEXT, raw_span TEXT NOT NULL, term_id TEXT NOT NULL, alias_id TEXT, cost REAL NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('alias','fuzzy')),
  outcome TEXT NOT NULL DEFAULT 'applied' CHECK (outcome IN ('applied','undone')),
  start_ts REAL, end_ts REAL, ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS lexicon_events_turn ON lexicon_events(turn_id);
CREATE TABLE IF NOT EXISTS lexicon_revisions (
  rev_id TEXT PRIMARY KEY, person_id TEXT NOT NULL DEFAULT 'owner', target_id TEXT NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('add_term','promote','propose_alias','support_alias','accept_alias',
                                 'block_alias','retire_alias','undo')),
  author TEXT NOT NULL, model TEXT, reason TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '[]',
  confidence REAL, run_id TEXT, ts REAL NOT NULL
);
```

The personality tables `appraisals`, `predictions`, `turn_signals`, `traits`, `trait_revisions`
and `personality_versions` take the DDL of `research/notes/personality_v2.md` R3 and R4 verbatim
(with `turn_signals.turn_id` referencing `turns`), plus:

```sql
CREATE TABLE IF NOT EXISTS humour_attempts (
  turn_id TEXT NOT NULL REFERENCES turns(turn_id), type TEXT NOT NULL,
  outcome TEXT CHECK (outcome IN ('landed','missed','neutral')), ts REAL NOT NULL,
  PRIMARY KEY (turn_id, type)
);
```

Identifiers gain `L-` lexicon term, `AL-` alias, `E-` lexicon event, `X-` lexicon revision, `A-`
appraisal, `PR-` prediction, `TR-` trait (personality_v2.md writes `T-`, which `turns` already
uses), `RV-` trait revision, `PV-` personality version.

The round-1 schema:

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS conversations (
  conversation_id TEXT PRIMARY KEY, started_ts REAL NOT NULL, ended_ts REAL,
  n_turns INTEGER NOT NULL DEFAULT 0, ingested_ts REAL, captured_ts REAL
);

CREATE TABLE IF NOT EXISTS turns (
  turn_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  speaker TEXT NOT NULL CHECK (speaker IN ('user','assistant')),
  channel TEXT NOT NULL CHECK (channel IN ('voice','text')),
  t_start REAL NOT NULL, t_end REAL NOT NULL, text TEXT NOT NULL,
  was_interrupted INTEGER NOT NULL DEFAULT 0, interrupted_at_fraction REAL,
  latency_to_first_audio_ms REAL, stt_mean_confidence REAL,
  end_of_turn_mode TEXT CHECK (end_of_turn_mode IN
    ('confident','gaze_commit','late_commit','hold_expired','text','proactive','barge_in')),
  bridge_source TEXT CHECK (bridge_source IN ('haiku_speculative','clip_bank','none')),
  bridge_text TEXT, task_id TEXT,
  user_valence REAL, user_arousal REAL, affect_conf REAL,
  injected_ids TEXT NOT NULL DEFAULT '[]',
  created_ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_conv_ts ON turns(conversation_id, t_start);
CREATE VIRTUAL TABLE IF NOT EXISTS turn_vec USING vec0(turn_id TEXT PRIMARY KEY, embedding float[768]);
CREATE VIRTUAL TABLE IF NOT EXISTS turn_fts USING fts5(text, content='turns', content_rowid='rowid');

CREATE TABLE IF NOT EXISTS pauses (
  pause_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, turn_id TEXT,
  started_ts REAL NOT NULL, ended_ts REAL NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('commit','resume')),
  end_of_turn_mode TEXT, ticks TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('committed','user_resumed','committed_then_resumed'))
);

CREATE TABLE IF NOT EXISTS memories (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('episode','fact','preference','reflection','lesson','stance',
                                     'procedure','anticipation','sleep_log')),
  text TEXT NOT NULL, attrs TEXT NOT NULL DEFAULT '{}',
  importance REAL NOT NULL, strength REAL NOT NULL DEFAULT 1.0,
  access_count INTEGER NOT NULL DEFAULT 0, last_accessed_ts REAL NOT NULL, created_ts REAL NOT NULL,
  valid_from REAL, valid_to REAL, supersedes_id TEXT REFERENCES memories(id),
  confidence REAL NOT NULL DEFAULT 0.7,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  source_turn_ids TEXT NOT NULL DEFAULT '[]', scope TEXT, author TEXT NOT NULL, run_id TEXT
);
CREATE INDEX IF NOT EXISTS memories_kind_status_ts ON memories(kind, status, created_ts);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_vec USING vec0(
  memory_id TEXT PRIMARY KEY, embedding float[768], kind TEXT, status TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(text, content='memories', content_rowid='rowid');

CREATE TABLE IF NOT EXISTS principle_revisions (
  rev_id TEXT PRIMARY KEY, principle_id TEXT NOT NULL REFERENCES memories(id),
  version INTEGER NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('create','promote','reword','rescope','add_example','merge','split',
                                 'demote','retire','restore','revert')),
  author TEXT NOT NULL, model TEXT, effort TEXT, reason TEXT NOT NULL,
  old_text TEXT, new_text TEXT, old_attrs TEXT, new_attrs TEXT,
  parent_ids TEXT NOT NULL DEFAULT '[]', observation_ids TEXT NOT NULL DEFAULT '[]',
  ts REAL NOT NULL, run_id TEXT
);
CREATE INDEX IF NOT EXISTS principle_revisions_pid ON principle_revisions(principle_id, version);

CREATE TABLE IF NOT EXISTS worker_tasks (
  task_id TEXT PRIMARY KEY, conversation_id TEXT, origin_turn_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('answer','research')), question TEXT NOT NULL,
  effort TEXT NOT NULL CHECK (effort IN ('low','medium','high')),
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed','cancelled')),
  created_ts REAL NOT NULL, started_ts REAL, finished_ts REAL,
  speech TEXT, detail TEXT, sources TEXT NOT NULL DEFAULT '[]', cost_usd REAL, error TEXT,
  injected_ids TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS sdk_runs (
  run_id TEXT PRIMARY KEY, role TEXT NOT NULL, model TEXT NOT NULL, effort TEXT NOT NULL,
  job_id TEXT NOT NULL, started_ts REAL NOT NULL, finished_ts REAL NOT NULL,
  num_turns INTEGER NOT NULL, cost_usd REAL, stop_reason TEXT, is_error INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sdk_runs_role_ts ON sdk_runs(role, started_ts);

CREATE TABLE IF NOT EXISTS proposals (
  proposal_id TEXT PRIMARY KEY, source TEXT NOT NULL, source_ref TEXT NOT NULL,
  priority INTEGER NOT NULL, instruction TEXT, text TEXT, evidence_ids TEXT NOT NULL DEFAULT '[]',
  created_ts REAL NOT NULL, expires_ts REAL NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('accepted','deferred','refused','expired','delivered')),
  resolved_ts REAL
);
CREATE INDEX IF NOT EXISTS proposals_ref ON proposals(source_ref);

CREATE TABLE IF NOT EXISTS heartbeat_log (
  tick_id TEXT PRIMARY KEY, tick_type TEXT NOT NULL, ts REAL NOT NULL, page TEXT,
  outcome TEXT NOT NULL CHECK (outcome IN ('quiet','finding','aborted')),
  summary TEXT, question TEXT, importance INTEGER, proposal_id TEXT, cost_usd REAL,
  ingested INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS presence_log (
  ts REAL NOT NULL, present INTEGER NOT NULL, identity TEXT, attention TEXT, activity TEXT, conf REAL);
CREATE TABLE IF NOT EXISTS presence_rollup (
  window_start REAL PRIMARY KEY, present_fraction REAL, dominant_activity TEXT,
  mean_valence REAL, mean_arousal REAL, n_frames_with_face INTEGER);

CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_ts REAL NOT NULL);
```

Kind-specific `attrs` follow `research/notes/memory.md` 3.2 and `research/notes/personality.md`
B8.5: `episode {conversation_id, t_start, t_end, n_turns, topics}` (a day summary `{day,
episode_ids}`), `fact {subject, related_ids}`, `anticipation {trigger, conversation_id, note_ids,
reason}`,
`stance {topic, evidence_refs, revisions, challenged_by_user, helpful, harmful}`,
`preference` and `lesson` `{stage, explicit, about, scope_tags, version, quote, turn_id, polarity,
what_went_wrong, error_class, rule_reason, examples, explicit_support, inferred_support, n_sessions,
first_seen_ts, last_support_ts, times_applied, times_violated, last_violated_ts, helpful, harmful,
contradictions_open, retired_reason, principle_id, observation_ids, relation}`,
`reflection {trigger, evidence_refs, escalation_id}`, `sleep_log {counts, markers, cost_usd,
duration_s}`, `gist {level: concept|work, page, wiki_section, title, authors, year, concept_slugs,
cues, relation, origin: heartbeat:H-…|worker:K-…|consolidation, page_sha256, verified_sha256,
verified_ts, verify_failures, encounters, last_encounter_ts, next_review_ts}`, `note {about, hint,
quote, turn_id, conversation_id}`, `episode` adds `{task_ids, open_task_ids}`, `trait` and
`appraisal` as in 3.20.2. A daily rollup carries `evidence_refs` with its episodes' ids, and a
`sleep_log` carries `conversation_id` and `t_start`. A memory carries `forgotten`, `restored_ts`
and `correction {ts, turn_id, old_text}` when the owner edits it through `MemoryTools`. The FTS
tables are external-content tables kept in step by the writing class in the same transaction.

Identifiers are short prefixed ULIDs: `C-` conversation, `T-` turn, `P-` pause, `M-` memory,
`R-` revision, `K-` task, `S-` SDK run, `Q-` proposal, `H-` heartbeat tick, `I-` intention,
`W-` waiting finding.

### 4.3 Folder access

The folder at `paths.wiki_dir` is the root Jarvis reads anywhere in. Claude clients of the
`responder`, `reflect`, `worker` and `heartbeat` roles reach it through the built-in `Read`, `Glob`
and `Grep` tools, bounded by `FolderPolicyHook`, and Jarvis's own Python code reads files under
the root through `WikiReader` (3.19), which lists, hashes and reads them with a real-path check
against the root, a text file with mode `"r"` and a PDF with `"rb"`. The gist writer and verifier
receive page text from `WikiReader` inside their prompts and run with no tools. Preflight refuses
a missing folder and every symlinked or hard-linked write location (3.17).

`WikiList` finds the wiki folders through `FileSearch.folders_named` (3.15), one Spotlight query
a day under the root, and the picks read the files that search and `find` return. The file tools
are bounded in four layers:

1. `FolderPolicyHook` (`PreToolUse`, matcher `Read|Glob|Grep|Write|Edit|NotebookEdit`) bounds every
   read to the read roots and every write to the task's write roots, and denies every target that
   matches a pattern in `deny`. The hook mirrors the bundled CLI's path normaliser: it trims
   JavaScript whitespace, maps `~` and `~/` onto the home directory, resolves against the `cwd`
   lexically and applies Unicode NFC. Every present `tool_input["file_path"]` and
   `tool_input["path"]` is a target; a call with neither targets the `cwd`. A `Glob` pattern with a
   `..` segment or a leading `~` segment is denied; every other pattern adds its search directory as
   a target, which for an absolute pattern is the part up to the last `/` before the first `*`, `?`,
   `[` or `{` (the `dirname` of a pattern of literal characters) and for a relative pattern the
   literal part up to its last `/` joined to the normalised `path`. The deny patterns apply to
   every target, the folder a `Glob` or `Grep` searches included. A call passes through with an
   empty decision when every target clears the deny patterns and lies inside a root both as
   normalised and after `os.path.realpath`; every other call is denied. Each root counts under its
   normalised spelling and its real path. The hook matcher uses `on_failure="block"`.
2. `WorkerPolicy` writes one settings file per session with `permissions.deny`, holding a `Read(...)`
   and an `Edit(...)` rule per deny pattern, the rules `Bash(osascript:*)` and `Bash(shortcuts:*)`,
   and the sandbox key when the sandbox is on. The read-only roles share one settings file of this
   form.
3. `tools` and `allowed_tools` carry the read tools. In auto mode a writing worker gains the
   mutating built-ins, and `WebSearch` and `WebFetch` stay in `tools` with each web call reaching
   the classifier; in safe mode the web tools stay in `allowed_tools`.
4. `permission_mode="dontAsk"` denies every call that would prompt. `setting_sources=["project"]`
   loads a folder's project settings and `CLAUDE.md` only in a trusted folder, and
   `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` keeps them out of every session elsewhere.

The `escalation` role runs with no tools and no folder access.

The panel tools read their source files through `ReadCheck`, which puts the same read roots, deny
patterns and `cwd` to the session's `FolderPolicyHook` and returns its reason for a refused path.
A shown page reads its own show folder through `loadFileURL:allowingReadAccessToURL:`, and its
navigations stay inside that folder through `LocalOnly`.

---

## 5. SDK topology

| Role | Client and lifetime | Model | Effort | Built-in tools | MCP tools | cwd | Hooks | Limits | Prompt |
|---|---|---|---|---|---|---|---|---|---|
| responder (System 1, mind and voice) | `ClaudeSDKClient`, one per run, the next opened in the background at each handover | haiku | `responder.effort` (medium) | `Read`, `Glob`, `Grep` with `responder.read_files` | `start_task`, `task_status`, `cancel_task`, `message_task`, `task_result`, `answer_task`, `relaunch_task`, `recall_deep`, `remember`, `mute`, `lexicon_correct`, `introduce`, `correct_speaker`, `forget_person`; `look` in the camera stage | `data/run/responder` | `FolderPolicyHook`; `UserPromptSubmit` returns the `TurnContext`; the request timeout and retry of D-079 | thinking adaptive, partial messages on, `DISABLE_AUTO_COMPACT=1`, the CLI's default turns | file: `SessionPrompt` |
| reflect (System 2, the silent self) | `ClaudeSDKClient`, one per conversation, replaced at a `RollingHandover`; opened on the first pass | opus | `reflection.effort` (medium) | `Read`, `Glob`, `Grep` over the root folder | `pass_thought`, `start_task`, `tasks`, `task_result`, `message_task`, `cancel_task`, `relaunch_task`, `subscribe`, `recall_deep` | root folder | `FolderPolicyHook` | thinking adaptive, `DISABLE_AUTO_COMPACT=1`, the CLI's default turns; handover at 500,000 tokens | file: rendered `reflect.md` with the `[Core]` lines of the learned principles and the calibration blocks |
| worker | `ClaudeSDKClient`, one per task, persisted under its `session_id` and reopened with `resume` | the task's model, `claude.roles.worker` (opus) as the default | per task: low, medium, high | `Read`, `Glob`, `Grep`, `WebSearch`, `WebFetch`; with `claude.permissions: auto` also the mutating built-ins | `think`, `recall_deep` | the task's folder or the root | `FolderPolicyHook`, `RepeatBreakerHook`, the `WorkerPolicy` settings file | `workers.max_budget_usd` $5/$10/$20 | file: `TaskContext.system_prompt_path` |
| escalation | `ClaudeSDKClient`, one per item | opus | from the request (high by default) | none | none | `data/run/escalation` | none | `workers.escalation_budget_usd` ($2) | file: `config/prompts/escalation.md` |
| sleep_agent | `ClaudeSDKClient`, one per pass or job; ingest has two queries | sonnet | medium (ingest, daily, gist revisions), low (gist rewrites, the handover summary) | none | none | `data/run/sleep`, `data/run/sleep_agent` (gists, handover summary) | none | the CLI's default turns per query; `sleep.ingest_budget_usd` $0.50, `sleep.daily_budget_usd` $1, `sleep.gist_budget_usd` $1, `responder.summary_budget_usd` $20 | file: rendered `sleep_ingest.md`, `sleep_ops.md`, `gist_revise.md`, `sleep_daily.md`, `handover_summary.md` |
| sleep_light | `ClaudeSDKClient`, one per light job | sonnet | low | none | none | `data/run/sleep_light` (gists), `data/run/lexicon` (curation) | none | the CLI's default turns; `sleep.gist_budget_usd` $1 (gists), `lexicon.curate_budget_usd` $0.50 | file: rendered `gist_write.md`, `lexicon_curate.md` |
| verifier | `ClaudeSDKClient`, one per check | haiku | low | none | none | `data/run/verifier` | none | the CLI's default turns; `sleep.check_budget_usd` $0.50, `character.verify_budget_usd` $0.50 | file: rendered `sentence_check.md`, `personality_verify.md` |
| lessons | `ClaudeSDKClient`, one per pass | sonnet | low | none | none | `data/run/lessons` | none | the CLI's default turns, `lessons.capture_budget_usd` ($0.50) | file: rendered `lessons_capture.md` |
| personality | `ClaudeSDKClient`, one per pass | sonnet | low (appraise, duel, probe judge), medium (character pass, portrait) | none | none | `data/run/personality` | none | the CLI's default turns per query; the `character.*_budget_usd` caps of 3.20.4 | file: rendered `personality_appraise.md`, `personality_duel.md`, `personality_character.md`, `probe_judge.md`, `personality_portrait.md` |
| probe | `ClaudeSDKClient`, one per probe | haiku | low | none | none | `data/run/probe` | none | the CLI's default turns, `character.probe_answer_budget_usd` ($0.50) | file: the shadow or active session prompt |
| heartbeat | `ClaudeSDKClient`, one per tick | sonnet | low | `Read`, `Glob`, `Grep` | `find_files`, `list_folder` | root folder | `FolderPolicyHook` | `heartbeat.max_budget_usd` ($1); `heartbeat.max_turns` (12) per query | file: rendered `heartbeat_wiki.md` |

Common to all roles in `safe` mode (the shipped default of `claude.permissions`; the worker role
differs in `auto`, 2.7): `setting_sources=[]`, `permission_mode="dontAsk"`, `disallowed_tools` for
the four mutating built-ins; common to all in both modes: `strict_mcp_config=True`, `--no-session-persistence` (System 1's session persists, D-492), `env` as in 3.11, absolute
paths for the system prompt and `cwd`, model alias from `ClaudeConfig.roles`, cost metered into
`sdk_runs` with role and job id, and the daily cap of the role from `budget.daily_usd` (D-034,
D-040). Effort is fixed per client, so a different effort means a different client.

### 5.1 Responder system prompt (`SessionPrompt`, assembled once per session)

In this order, written to `data/run/responder/<job_id>.md`:

1. The constitution: `CoreCharacter.sections(character.constitution_sections)`, byte for byte.
2. `responder.md` through `PromptLibrary`, with `jarvis.md` and `paradigm.md` included (3.21): the line format and tags, the privacy rules, how the mind decides address
   (`<|nothing|>`, `mute`), how it speaks, how it thinks (hard questions through, easy turns at
   once), who Jarvis is to the owner (one person, first person, its body and home from the
   sections below, research and memory as its own work), remembering, hearing, routing (answer
   directly for conversation, task status, `[Memory]` lines and its own reasoning; `start_task`
   for reading work with effort `low`, `medium` or `high` by difficulty, then one first-person
   sentence that it is looking into it), introductions (`introduce`), corrections of
   attribution (`correct_speaker`), gists as recollection, character and the humour tag of 3.20.6.
3. The character layer: `CharacterBlock.for_session()`, "## Who I am now" (at most 8 lines, 300
   tokens).
4. "## My body" and "## Where I live" from `BodyFacts` (3.8.6).
5. Tier 1: one `[Core]` line per core memory in rank order (3.23); a core rule reads as its
   self-model line, every other core memory as `<id> | <kind> | <text>`.
6. Tier 3: one `[Index]` line per topic (3.23).
7. The lexicon terms line (3.18.6).
8. For a session that continues a conversation after a handover, "## This conversation so far":
   the rolling summary and the carried lines word for word (3.8.5).

Its ids become the session part of every turn's `injected_ids`. A session opened at a
conversation's start carries nothing of the previous conversation; gists and the things Jarvis
meant to tell the owner reach a turn through its context (5.2), which keeps the prompt stable for
the session.

### 5.2 Per-turn context (`TurnContext`, `UserPromptSubmit` `additionalContext`)

`ContextAssembler.for_turn` returns paradigm lines (3.21), written through `SignalRenderer`, in
this order:

```
[Said aloud]: every earlier assistant turn's spoken words, one line per turn
[Context]: the time block (TimeSense), then the human state of a camera stage
[Task]: one line per queued or running task of System 1, or "nothing running"; its tasks of this conversation finished in the last 24 h; "delivered: ..." lines; "still to tell <owner>: ..." for expired undelivered proposals that pass the relevance floor
[Second thought]: one line per queued second thought of the conversation, oldest first
[Background thought]: the queued side notes of the conversation as one line, oldest first
[Memory]: recalled items above the relevance floor (ref, kind, age, confidence, text), at most memory.recall_guard_items within the token budget; at most 2 gist lines; principle lines of SelfModel.for_scope
[Style]: CharacterBlock.for_turn lines: at most 2 traits, 80 tokens, plus a 3-trait refresh every 8th turn
```

Reading the thought queue through `ThoughtPort.take` hands those thoughts to the turn and resolves
them as `absorbed`. `ContextAssembler.reflection_blocks` returns the `[Core]` lines of the learned
principles that `ReflectionPrompt` writes for System 2.

`ContextAssembler.speakers` adds the `[Context]` lines of who spoke the turn: `Channel: spoken.`
or `typed.`, a line stating the owner's name is unknown while it is (OWNER NAME placeholder),
`Present: <names>.`, one `Speaker changed from <a> to <b>.` per change of speaker within the
turn's runs, and `Identity: <name> <band>, ...` for the speakers of the turn. `speech` adds one
speech line per run (`[Person: Alex]: ...`, `[Guest 1]: ...`); a typed turn is the owner's
words. `HearingNotes` appends `[Hearing]: heard poorly: "<word>", ...`. The `UserPromptSubmit`
hook returns the assembled context. Budget: 1,730 tokens; at the budget the lowest-scored
memories go first, then the second gist, then the last principles, then the refresh lines. Tier 2
memories already in the session (in its prompt or an earlier turn) stay out (3.23).

## 6. Latency budget, end of user speech to first audio

t = 0 is the end of the speaker's last word (the VAD stop). Components: commit `t_min_ms` (450 ms)
to `t_max_ms` (2.35 s) from the end-of-turn policy, fitted from the logged pauses; lexicon matcher
under 1 ms `[measured]`; Pocket TTS first chunk 0.07 to 0.12 s `[measured]`; device
latency 0.055 s `[measured]`; final STT flush 0.20 s for 5 s of speech, 0.39 s for 13.5 s
`[measured]`, 0.40 s in the WP25 runs; context assembly runs beside the flush from the commit;
the reply's first query starts at the pause in the best case (3.8.3), so a reply whose words cover
the committed words has its first sentence ready to play at commit; System 1's first token
arrives 0.8 to 1.3 s after its query (D-062). The flush and the context run at once, and the
reply's committed query starts about 0.03 s after the flush ends `[measured]`.

| Path | First sound | Composition | Content audio |
|---|---|---|---|
| Reply adopted from the pause | at commit when its words cover the committed words | commit + 0.07-0.12 TTS + 0.055 device | the adopted sentences play as they arrive |
| Reply worded at commit | **0.85 to 1.26 s** after the commit `[measured, D-062]` | commit + one Haiku query + 0.07-0.12 TTS + 0.055 device | System 1's first complete sentence |
| Hard question | System 1's first complete sentence | as above | the answer follows; this one model writes every word |
| Research task | System 1's first complete sentence | as above | its first-person "I'm looking into that" follows; the worker's result arrives as a `[Task]` injection and System 1 words it at **15 to 40 s** (first tool 2.71 s, wall 12-35 s `[measured]`), once the owner has been silent 1 s |
| Typed turn (`--text` or terminal input) | the first sentence is written | written text counts as instant | System 1's answer as above |
| Key barge-in | silence 0.02 to 0.07 s after Enter | stop 16 ms + device 55 ms | — |
| Voice barge-in (flag on) | silence about 0.6 s after onset | 500 ms detection + < 100 ms stop | — |

Human reference: mean response offset about 0.24 s, upper bound of the normal window about 0.76 s
(Stivers et al. 2009 via arXiv:2404.16053); the thinking-aloud norms of
research/notes/thinking_aloud.md put the first sound by 0.7 s (1.0 s at most) and silences after a
move at 2 to 4 s. The 600 ms floor trades about 0.3 s per confident end for holding the owner's
complete-sounding mid-thought pauses (turn_taking_v2.md section 3), and calibration lowers it
within its bound when the log allows. On a hard turn the first sound is System 1's first complete
sentence, so the owner's measured first-sound number is the time to that sentence.

---

## 7. RAM budget, local models

| Component | Resident | Basis |
|---|---|---|
| Parakeet TDT 0.6B v3 (MLX), STT | 1.13 GB | `[measured]` probe RSS |
| Pocket TTS 100M (torch CPU) | 0.91 GB | `[measured]` probe RSS |
| Silero VAD ONNX + Smart Turn v3.2 ONNX (8.7 MB) + sounddevice | 0.30 GB | `[measured]` probe RSS |
| MediaPipe Face Landmarker + Pose Landmarker lite | 0.25 GB | `[measured]` 171 MB and 195 MB process peaks sharing one runtime `[estimate for the pair]` |
| EmotiEffLib enet_b0_8_va_mtl ONNX (16 MB) | 0.10 GB | `[documented]` |
| EmbeddingGemma-300M bf16 (MLX, `mlx-embeddings`) | 1.30 GB | `[measured]` process RSS (`ps`) after the model loaded and embedded one text, which includes the Python and MLX imports; the weight file is 0.62 GB |
| CAM++ speaker embedder (sherpa-onnx, 29.6 MB model) | 0.34 GB peak | `[measured]` peak RSS of the E3 run, which includes 913 s of resident audio (`research/notes/speaker_embedder_e3.md`) |
| OpenCV, camera buffers, SQLite and sqlite-vec, Python | 0.35 GB | `[estimate]` |
| **Thin-slice total** | **about 3.4 GB** | sum of probe RSS figures, which double-count the interpreter, so the shared process lands below it |
| Round 2, camera off: minus MediaPipe, EmotiEffLib and camera buffers; plus librosa pYIN, scikit-learn and the lexicon's ordinary-word set | **about 3.0 GB** | `[estimate]`; the MLX peak of 2.07 GB for Parakeet with all decoding modes is the largest single item `[measured]` |
| Phase 2: InsightFace buffalo_s owner check | +0.30 GB | `[documented]` |
| Phase 2: MobileCLIP-S0 or SigLIP base scene-change encoder | +0.15 to 0.40 GB | `[documented]` parameter counts |
| Phase 2: mlx-whisper small as alternative STT (replaces Parakeet when selected) | 0.91 GB | `[measured]` |
| Phase 2: Laya ONNX int8 decision model | +0.40 GB | `[estimate]` Cortex 3.5 |
| **Total with all phase-2 additions** | **about 4.7 GB** | under the 6 GB ceiling |

The Claude CLI child processes (System 1, System 2, a handover session while one runs, up to two
workers, one maintenance pass) sit outside the local-model ceiling;
their RSS is `[unmeasured]`.

---

## 8. Risks and open measurements

### 8.1 Risks

1. **One process, four native runtimes.** MLX (Parakeet), torch (Pocket TTS), onnxruntime (Silero,
   Smart Turn, EmotiEffLib) and MediaPipe share one process and the GIL. Audio callback
   underruns or VAD jitter show up as clicks and late commits. Measure: sounddevice `status` flags and
   callback timing with every model active. Contingency: move `VisionService` into a spawned process
   that sends the same pydantic records over a `multiprocessing` queue; the ports stay unchanged.
2. **Self-interruption and censored labels.** Laptop speakers feed the microphone. With
   `audio.echo_cancel` on, AEC3 removes Jarvis's voice from the microphone against the samples
   it plays (D-463); the microphone feeds the name search while Jarvis speaks, so the owner's
   name alone cuts a reply. With `echo_cancel` off, half-duplex holds: the microphone drops each
   block during playback, and a resume after the first audio
   goes unheard, which censors most normal-mode commits. Patient sessions give the calibrator
   uncensored labels.
3. **System 1's pace.** Every spoken word comes from one Haiku session at medium effort. A long
   thinking turn leaves the room waiting for the first complete sentence; the prompt's short
   first sentence and the reply started at the pause carry that. Measure time to the first
   sentence and daily responder cost from `sdk_runs`.
3a. **System 2's bar.** A second thought interrupts System 1 at once, so a wrong one costs a
   correction in front of the person. `grounds`, the high bar and the calibration block carry
   that; M4 measures the rate of false second thoughts on clean conversations and how often
   System 1 declines each kind.
4. **Billing and login.** Subscription-login SDK use draws from plan limits under rules that the
   support article leaves ambiguous; an `ANTHROPIC_API_KEY` in the environment bills the API, so
   `Preflight` refuses to start when the variable exists. `claude.config_dir` defaults to the
   existing login; a repo-local directory needs the owner to run `CLAUDE_CONFIG_DIR=data/claude claude auth login` himself, which creates a Keychain
   item (decision pending in `docs/DECISIONS.md`).
5. **Model JSON replies.** The sleep, lessons, lexicon, character and heartbeat passes
   and the workers depend on structured replies. Every reply is parsed defensively (`JsonReply`
   with pydantic): a malformed reply is logged and skipped or, for workers, repaired once; a
   failed pass leaves its conversation pending for the next drain; no component stops on a bad
   reply.
6. **Wiki in cloud-synced storage.** Online-only placeholder files may download on first `Read` or
   fail; Glob over the whole tree may be slow. Measure first-read latency on a cold page.
7. **End of turn on the owner's voice.** Smart Turn separated 17 logged pauses cleanly (holds at or
   below 0.69, ends at or above 0.93); the sample is small, prosody thresholds rest on synthetic
   audio, and streaming partials drop about half of the fillers, so the hold-word rule sees the raw
   partial tokens of the moment. The `committed_then_resumed` rate per 100 commits, printed at
   session end, and `jarvis calibrate` are the metrics.
8. **Long utterances.** Final flush grows past 0.39 s beyond 13.5 s of speech; streaming partial cost
   grows with utterance length.
9. **Memory error amplification.** A wrong fact admitted once propagates through retrieval.
   Provenance in `source_turn_ids`, the sentence check before every ingest commit, and the task
   records block carry the mitigation. A gist answer can carry a confident error; verification
   against the page, the categorical-number rule and the "page is the authority" header mitigate
   it.
10. **Licences.** Pocket TTS weights are CC-BY-4.0 under a gated card with a prohibited-use policy;
    EmotiEffLib Apache-2.0; MediaPipe Apache-2.0; Smart Turn BSD-2; rapidfuzz MIT; scikit-learn
    BSD-3; librosa ISC; all fit personal use.
11. **EmotiEffLib on Python 3.13** installs per the resolver but is unmeasured; `AffectAnalyzer` is
    optional by config so vision runs without it.
12. **Schema migration over the owner's data.** The rebuild of `memories` runs once on the live file;
    the verified snapshot in `data/backups/` and the count, key and FTS checks bound the risk.
13. **Wrong lexicon aliases.** A wrong active alias rewrites a real word in every transcript. The
    guards of 3.18.5, two-conversation acceptance (three for ordinary-word phrases) and undo-driven
    retirement bound it. Voice turns store only the corrected text (3.7.5), so the raw Parakeet text
    of a turn is out of reach of the curator and of later audits.
14. **Character drift.** A slowly evolving layer can drift from the constitution or towards the
    owner's views. The evidence, rate and magnitude gates, the constitution check, the probes and
    rollback of 3.20.3 carry the mitigation; personality.md [P4] and [P5] report that questionnaire
    scores are unstable, so the probes are behavioural.

### 8.2 Open measurements

| Item | Decides |
|---|---|
| `ClaudeSDKClient.connect()` time per role | warm worker pool in phase 2; responder pre-connect timing |
| Opus long-context latency of the mind past 300k tokens (D-039 was measured on Haiku) | `handover_at` for the Opus mind |
| Interrupt on the Opus mind mid-thinking and the history it leaves | barge-in note wording |
| Context assembly time (embed + vec + FTS + scoring) at 10k rows | 60 to 80 ms target |
| EmbeddingGemma on MLX latency (8.5 / 9.8 / 18.5 ms for 4 / 25 / 120 words) and RSS on this Mac | embedder choice, D-559 |
| Combined process RSS and CPU with every model loaded and the camera on | RAM table, risk 1 |
| RSS of each Claude CLI child process | concurrency caps |
| Pause commit rate and false-commit rate | fusion thresholds |
| MediaPipe Pose lite activity accuracy at the desk | activity rules |
| EmotiEffLib latency on M1 Pro | affect rate |
| Built-in tool input field names (`file_path`, `path`) as seen by the hook | confinement correctness |
| Pocket TTS and Parakeet accepting local model paths | `fetch-models` layout |
| Cold `Read` latency on a cloud-synced wiki | worker wall time |
| Gist threshold 0.70 on 30 logged turns plus the replay set | gist slot admission |
| Haiku as sentence judge against a Sonnet judge on 20 gists with 5 planted false sentences | verifier role |
| Gist write cost on 10 real pages (estimate 0.01 to 0.04 USD) | light-tier cap |
| `pass_scope` duration during a long pass and the turn-log wait it causes (target under 100 ms) | precomputed vectors |
| End-of-turn policy against the round-1 rule on two patient sessions (`jarvis calibrate`) | D-019 acceptance: false-commit rate at most 5 %, median end commit at most 800 ms |
| Lexicon matcher time at 200 active entries with rapidfuzz | `max_active` |
| Probe-score noise across repeated runs of the same prompt | `probe_tolerance` |
| Loopback echo test (the owner) | phase 2b AEC |
| Address accuracy of the mind's `<|nothing|>`: 50 labelled multi-person turns, with the `[Context]` lines, the draft outcome and the reply logged per turn (E12) | whether the evidence lines carry enough |
| Parakeet's commas around the name: precision, recall and false wakes per hour of the comma wake over sentences that address and mention Jarvis (E6) | whether the wake rule holds in a second language |
| Identity bands on family voices and short segments (embedding accuracy falls below 3 s) | the identity pass's refit and the corrections people make |
| Size and first-token time of the core tier at 25000 tokens on `data/jarvis.db` (E7) | `memory.core_budget_tokens` |
| Largest per-turn tier-2 count on the logged turns | `memory.recall_guard_items` |
| Clause-level silences in 20 real turns, and a steer cutting a playing utterance at the clause boundary (E10) | the steer cut rule of `SpokenReply` |
| Cover of the committed words by the reply started at the pause on live turns | the cover rule of `Responder._adopts` (`brain/responder.py`) |

Round-3 risks. A reply started at the pause plays on a room that was talking among itself when
System 1 then answers `<|nothing|>`; both read the same `[Context]` lines, and E12 counts these
turns. An
embedding model that recognises a person from short segments errs more on family voices than on
strangers, so a private memory needs a `known` band. An `auto` worker writes wherever the auto
permission mode admits; the instance's local config is the one switch.
