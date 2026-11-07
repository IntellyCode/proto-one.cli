# Jarvis thin-slice implementation plan

The thin slice is the first milestone: every part of Jarvis wired end to end from the terminal,
English only. It is built from twelve work packages (WP) in four waves. Contracts referenced as
"A3.7" point to section 3.7 of `docs/ARCHITECTURE.md`.

## Rules for every work package

Each implementation brief carries the safety rules of `CLAUDE.md` and `research/PROGRESS.md`
verbatim, plus these:

- Load the `coding-skill`. File changes go through Read, Write and Edit.
- Create only the files the package lists, plus test fixtures under its own `tests/<component>/`
  directory. Shared files owned by another package (`pyproject.toml`, `config/jarvis.yaml`, contract
  models, fakes) change only through a report to the orchestrator.
- Dependencies are installed once, by the orchestrator, in step D0 below. A package that finds a
  missing dependency reports it.
- Unit tests use synthetic audio (numpy sine, noise, silence), synthetic images (numpy arrays,
  drawn shapes), temporary SQLite files, and `FakeClaudeGateway`. Tests that need downloaded weights
  carry `@pytest.mark.models`; tests that make a live Claude call carry `@pytest.mark.sdk`; both are
  deselected by default. Nothing in `tests/` opens the camera or the microphone.
- Each SDK-using package ships exactly one `@pytest.mark.sdk` integration test.
- Done means: `uv run ruff check src tests` is clean, `uv run pytest -q` is green, every acceptance
  box is ticked with evidence.
- Stop condition, verbatim from the coding skill:

  > The implementer stops, reverts by hand every change it made, and reports with evidence where any
  > of these holds:
  > - An assumption proves false.
  > - A change from *Currently* to *Must* breaks an invariant.
  > - A change from *Currently* to *Must* is mutually exclusive with a preserved behaviour.
  > - The change reaches into files the plan does not name, or gives a file a second class of
  >   behaviour — one file, one struct, one class of behaviour, each function doing one thing, so the
  >   cost of changing a behaviour stays inside one file, or one file and its callers where the
  >   contract changes.
  > - A *Currently* section is inexact.
  >
  > An implementer that disagrees writes no code and reports what it would do instead.

  Scope: a stop anywhere inside a package stops that whole package, since its files share contracts.
  Packages in the same wave are independent, so a stop in one leaves the others running.

## Dependency step D0 (orchestrator, before wave 1)

One command, run in the project root before any package starts:

```
uv add "numpy==2.5.4" "sounddevice==0.5.6" "soundfile==0.14.0" "onnxruntime==1.31.1" \
       "silero-vad==6.2.3" "parakeet-mlx==0.7.0" "mlx==0.32.4" \
       "pocket-tts==4.0.1" "torch==2.15.0" \
       "mediapipe==1.2.2" "opencv-python>=4.14,<5" "emotiefflib==1.1.1" \
       "sqlite-vec==0.1.9" "fastembed==0.9.1" \
       "prompt-toolkit>=3.0" "huggingface-hub>=0.30" "python-ulid>=3.0"
```

Every version except `emotiefflib`, `fastembed`, `prompt-toolkit`, `huggingface-hub` and
`python-ulid` was installed on Python 3.13 on this machine by a research agent. No Homebrew step:
`sounddevice` bundles PortAudio, and `ffmpeg`, `portaudio` and `speex` are already installed.

## Waves

| Wave | Packages | Starts when |
|---|---|---|
| 1 | WP01 Contracts, config, bus | D0 run |
| 2 | WP02 SDK gateway, WP03 Memory store, WP04 Audio input, WP05 Speech output, WP06 Vision | WP01 merged |
| 3 | WP07 Turn-taking, WP08 Brain and personality, WP09 Workers, WP10 Sleep agent and lessons consolidator, WP11 Heartbeat | WP02 and WP03 merged (WP07 also needs nothing from WP04 to WP06 beyond the ports in WP01) |
| 4 | WP12 Integration, terminal UI, CLI | all of waves 1 to 3 merged |

---

## WP01 Contracts, configuration and event bus

Implements A3.1, A3.2, A3.3. Consumes nothing.

Files:
- `src/jarvis/contracts/__init__.py` (re-exports the literals, records, events and ports),
  `src/jarvis/contracts/literals.py`.
- `src/jarvis/contracts/records/__init__.py` and one file per record in A3.1.2: `word.py`,
  `face_frame.py`, `expression.py`, `turn_record.py`, `pause_record.py`, `memory.py`, `memory_op.py`,
  `recalled_item.py`, `principle_revision.py`, `task_request.py`, `worker_task_record.py`,
  `speech_proposal.py`, `bridge_snapshot.py`, `spoken_result.py`, `playback_cut.py`,
  `sdk_run_record.py`, `heartbeat_record.py`, `conversation_record.py`.
- `src/jarvis/contracts/events/__init__.py`, `event.py`, and one file per event in A3.1.3:
  `vad_frame.py`, `speech_started.py`, `speech_stopped.py`, `partial_transcript.py`,
  `final_transcript.py`, `human_state.py`, `presence_transition.py`, `presence_rollup.py`,
  `turn_state_changed.py`, `turn_recorded.py`, `user_text_submitted.py`, `stop_requested.py`,
  `worker_event.py`, `proposal_resolved.py`, `conversation_started.py`, `conversation_ended.py`,
  `maintenance_finished.py`, `heartbeat_ticked.py`, `sdk_run_recorded.py`.
- `src/jarvis/contracts/ports/__init__.py`, `speech_input_port.py`, `speech_output_port.py`,
  `face_source_port.py`, `responder_port.py`, `bridge_port.py`, `task_port.py`, `proposal_port.py`.
- `src/jarvis/config/__init__.py` (exports `JarvisConfig`), `jarvis_config.py`, `paths_config.py`,
  `claude_config.py`, `audio_config.py`, `tts_config.py`, `vision_config.py`, `turns_config.py`,
  `bridge_config.py`, `responder_config.py`, `workers_config.py`, `memory_config.py`,
  `lessons_config.py`, `heartbeat_config.py`, `budget_config.py`, `ui_config.py`, `time_config.py`.
- `config/jarvis.yaml` with every default from A3.3.
- `src/jarvis/bus/__init__.py` (exports `EventBus`), `event_bus.py`, `subscription.py`.
- `src/jarvis/ids.py`: pure function `new_id(prefix: str) -> str` (prefixed ULID, A4.2).
- `pyproject.toml`: pytest `markers` (`models`, `sdk`) and `addopts = "-m 'not models and not sdk'"`.
- Tests: `tests/contracts/test_records.py`, `tests/contracts/test_events.py`,
  `tests/contracts/test_speech_proposal.py`, `tests/config/test_jarvis_config.py`,
  `tests/bus/test_event_bus.py`, `tests/test_ids.py`.

Dependencies to add: none beyond D0 (uses pydantic, pyyaml, loguru, numpy, python-ulid).

Test strategy: round-trip every model through `model_dump_json` and `model_validate_json`; frozen
events reject mutation; `SpeechProposal` rejects both or neither of `instruction` and `text`;
`JarvisConfig.load` reads `config/jarvis.yaml` and an override file that changes one nested value;
bus delivers by `isinstance`, preserves order, drops the oldest on overflow, and delivers events
published from a worker thread through `publish_threadsafe`.

Acceptance:
- [ ] Every model and field in A3.1.2 and A3.1.3 exists with the listed types.
- [ ] The ports in A3.1.4 are `typing.Protocol` classes with the listed signatures.
- [ ] `JarvisConfig.load(Path("config/jarvis.yaml"))` returns the A3.3 defaults.
- [ ] Bus tests cover order, type filtering, overflow and threadsafe publish.
- [ ] `uv run pytest -q` and `uv run ruff check src tests` pass.

Depends on: nothing.

---

## WP02 SDK gateway

Implements A3.11 and the option sets of A5. Consumes A3.1, A3.3.

Files:
- `src/jarvis/sdk/__init__.py` (exports `ClaudeGateway`), `claude_gateway.py`, `client_factory.py`,
  `sdk_session.py`, `sdk_message.py`, `text_delta.py`, `tool_call.py`, `assistant_text.py`,
  `run_result.py`, `wiki_confinement_hook.py`, `tool_budget_hook.py`, `run_sink.py`,
  `budget_ledger.py`, `json_reply.py` (class `JsonReply` with
  `parse(text: str, model: type[T]) -> T`, which extracts the first JSON object from a reply).
- `tests/fakes/__init__.py`, `tests/fakes/fake_sdk_session.py` (`FakeSdkSession`: replays a scripted
  list of `SdkMessage`s per `ask()` call, records prompts, honours `interrupt()`),
  `tests/fakes/fake_gateway.py` (`FakeClaudeGateway`: maps role to a queue of scripts, records the
  options each `open()` received), `tests/fakes/fake_run_sink.py`.
- Tests: `tests/sdk/test_client_factory.py`, `tests/sdk/test_sdk_session.py`,
  `tests/sdk/test_wiki_confinement_hook.py`, `tests/sdk/test_tool_budget_hook.py`,
  `tests/sdk/test_budget_ledger.py`, `tests/sdk/test_json_reply.py`,
  `tests/sdk/test_live_gateway.py` (`@pytest.mark.sdk`: one Haiku query, `max_turns=1`, asserts a
  `TextDelta` and a `RunResult` with a cost).

Dependencies to add: none.

Test strategy: `ClientFactory.options` for each of the seven roles matches the A5 table (model alias,
effort, tools, `allowed_tools`, `disallowed_tools`, `setting_sources == []`, `permission_mode`, env
keys, file-form system prompt, hooks present); `SdkSession` translates hand-built SDK message objects
(`StreamEvent` with a `text_delta`, `AssistantMessage` with `ToolUseBlock`, `ResultMessage`) into
`SdkMessage`s, using a stub client object; the confinement hook allows a path inside a temporary
"wiki" directory, denies `..` escapes and symlinks pointing outside, and allows path-less calls;
the budget hook denies the call after the cap and the third identical call; `BudgetLedger` refuses
once `FakeRunSink.spent_today` reaches the cap.

Acceptance:
- [ ] Every Claude call path in Jarvis can be built from `ClaudeGateway.open(role, effort, job_id, ...)`.
- [ ] Role-to-model mapping comes only from `ClaudeConfig.roles`.
- [ ] Each `RunResult` produces one `SdkRunRecord` through the sink and one `SdkRunRecorded` event.
- [ ] `FakeClaudeGateway` and `FakeSdkSession` are usable by WP07 to WP11.
- [ ] The live test passes when run with `uv run pytest -m sdk tests/sdk` (run once by the
      orchestrator, result reported).

Depends on: WP01.

---

## WP03 Memory store

Implements A3.12 and A4.1, A4.2. Consumes A3.1, A3.3, `RunSink` from A3.11 (structural typing; the
protocol file lands with WP02 in the same wave, so this package matches its signature).

Files:
- `src/jarvis/memory/__init__.py` (exports `MemoryStore`), `memory_store.py`, `database.py`,
  `schema.sql`, `embedder.py`, `turn_log.py`, `pause_log.py`, `memory_repository.py`,
  `revision_log.py`, `retriever.py`, `scoring.py` (pure functions), `kv_store.py`,
  `presence_store.py`, `task_store.py`, `sdk_run_log.py`, `proposal_store.py`, `heartbeat_log.py`,
  `conversation_store.py`, `transcript_renderer.py`.
- `tests/fakes/fake_embedder.py` (`FakeEmbedder`: deterministic 768-d unit vectors from a hash of
  the text's word set, so overlapping texts have high cosine).
- Tests: `tests/memory/test_database.py`, `test_turn_log.py`, `test_pause_log.py`,
  `test_memory_repository.py`, `test_revision_log.py`, `test_retriever.py`, `test_scoring.py`,
  `test_kv_store.py`, `test_presence_store.py`, `test_task_store.py`, `test_sdk_run_log.py`,
  `test_proposal_store.py`, `test_heartbeat_log.py`, `test_conversation_store.py`,
  `test_transcript_renderer.py`, `test_embedder.py` (`@pytest.mark.models`).

Dependencies to add: none beyond D0 (`sqlite-vec`, `fastembed`, `numpy`).

Test strategy: every test opens a fresh database in `tmp_path`; schema applies twice idempotently;
`MemoryRepository.apply` with author `sleep_agent` and kind `lesson` raises `ValueError`, and so does
author `lessons` with kind `fact`; `update` archives the target and links `supersedes_id`; FTS and
vec rows follow every insert and update; `Retriever.recall` ranks a relevant fresh memory above an
irrelevant one and a relevant fresh one above the same text 30 days old with strength 1; touched
memories double strength up to the cap; budget trimming stops at the token budget; `recall` excludes
turns of the given conversation; `SdkRunLog.spent_today` sums only the current local day.

Acceptance:
- [ ] `schema.sql` equals A4.2 and loads with sqlite-vec on Python 3.13.
- [ ] Every class in A3.12 exists with the listed methods and runs its SQL on the `db` thread.
- [ ] The ownership rule is enforced and tested.
- [ ] Retrieval scoring matches the A3.12 formula in `scoring.py` with unit tests on known values.
- [ ] `MemoryStore` subscribes to `PresenceTransition`, `PresenceRollup` and `ProposalResolved` and
      persists them.

Depends on: WP01.

---

## WP04 Audio input

Implements A3.4 and `SpeechInputPort`. Consumes A3.1, A3.2, A3.3.

Files:
- `src/jarvis/audio/__init__.py` (exports `SpeechInput`), `speech_input.py`, `mic_stream.py`,
  `vad_model.py`, `vad_hysteresis.py`, `utterance_buffer.py`, `streaming_transcriber.py`, `words.py`
  (pure functions).
- Tests: `tests/audio/test_vad_hysteresis.py`, `test_utterance_buffer.py`, `test_words.py`,
  `test_streaming_transcriber.py` (fake model object exposing `transcribe` and `transcribe_stream`),
  `test_speech_input.py` (fake `MicStream` driven by synthetic blocks, fake `VadModel` returning
  scripted probabilities, fake transcriber), `test_vad_model.py` (`@pytest.mark.models`: real
  Silero on 2 s of silence returns probabilities below 0.2), `test_parakeet_live.py`
  (`@pytest.mark.models`: transcribes the WAV at `$JARVIS_TEST_WAV` when set).

Dependencies to add: none beyond D0.

Test strategy: hysteresis fires `start` after two frames at 0.8 and `stop` after two at 0.3, and
ignores single-frame spikes; the buffer keeps 300 ms of pre-roll; `words.py` joins `" qu"`, `"ick"`
into `"quick"` and converts times to wall clock; `SpeechInput` publishes `VadFrame` per block,
`SpeechStarted`/`SpeechStopped` at the edges, one partial per 0.5 s of speech, and a
`FinalTranscript` from `flush()`; `set_muted(True)` drops blocks before VAD and publishes `VadFrame`
with `muted=True`; the last chunk is padded to the fixed length.

Acceptance:
- [ ] `SpeechInput` satisfies `SpeechInputPort` (checked with a `typing` assignment in a test).
- [ ] VAD runs with onnxruntime intra- and inter-op threads set to 1.
- [ ] Parakeet runs only on the `stt` thread; partial jobs queued behind a final job are dropped.
- [ ] `recent_audio(8.0)` returns the last 8 s of the current utterance at 16 kHz.
- [ ] Unit tests run without weights.

Depends on: WP01.

---

## WP05 Speech output

Implements A3.5 and `SpeechOutputPort`. Consumes A3.1, A3.3.

Files:
- `src/jarvis/speech/__init__.py` (exports `SpeechOutput`), `speech_output.py`,
  `pocket_tts_engine.py`, `clause_splitter.py`, `audio_player.py`, `clip_bank.py`,
  `text_speech_output.py`.
- Tests: `tests/speech/test_clause_splitter.py`, `test_audio_player.py` (fake stream whose callback
  the test calls block by block), `test_speech_output.py` (fake engine yielding sine chunks),
  `test_clip_bank.py`, `test_text_speech_output.py`, `test_pocket_tts_engine.py`
  (`@pytest.mark.models`: synthesizes a short sentence and stops mid-way).

Dependencies to add: none beyond D0.

Test strategy: the splitter closes clauses at sentence punctuation, at commas after 6 words, keeps
decimals such as "3.2" and abbreviations such as "e.g." intact, and strips markdown; the player
drains the bridge lane before the answer lane, switches at clause boundaries, reports the fraction
played, and `stop()` empties both lanes and returns the cut clause; `SpeechOutput.say` returns a
`SpokenResult` with `first_audio_ts` and the spoken text, and after `stop()` a `PlaybackCut` with
`spoken_prefix` equal to the played clauses plus the played share of the cut clause's words;
`TextSpeechOutput.say` writes the joined text and returns immediately.

Acceptance:
- [ ] `SpeechOutput` and `TextSpeechOutput` satisfy `SpeechOutputPort`.
- [ ] Engine and voice come from `TtsConfig` (`engine="pocket"`, `voice` name or WAV path).
- [ ] Pocket TTS runs only on the `tts` thread and receives the stop event.
- [ ] `ClipBank` renders only when `bridge.clip_bank` is true.
- [ ] Unit tests run without weights or an audio device.

Depends on: WP01.

---

## WP06 Vision

Implements A3.6 and `FaceSourcePort`. Consumes A3.1, A3.2, A3.3.

Files:
- `src/jarvis/vision/__init__.py` (exports `VisionService`), `vision_service.py`, `camera.py`,
  `face_analyzer.py`, `face_observation.py`, `gaze_classifier.py`, `pose_analyzer.py`,
  `pose_observation.py`, `activity_classifier.py`, `affect_analyzer.py`, `face_ring_buffer.py`,
  `state_aggregator.py`, `description_template.py`, `blendshapes.py` (pure mapping functions from
  MediaPipe blendshape scores and the transformation matrix to `FaceFrame` fields and Euler angles).
- Tests: `tests/vision/test_blendshapes.py`, `test_gaze_classifier.py`,
  `test_activity_classifier.py` (synthetic keypoint sequences for typing, reading, on_phone,
  leaning_back, absent, walking_away), `test_face_ring_buffer.py`, `test_state_aggregator.py`,
  `test_description_template.py`, `test_vision_service.py` (fake camera yielding numpy frames, fake
  analyzers), `test_face_analyzer.py` (`@pytest.mark.models`: blank frame yields
  `face_present=False`).

Dependencies to add: none beyond D0.

Test strategy: blendshape mapping on hand-built score dicts; Euler decomposition of known rotation
matrices; gaze classes at cone boundaries; activity rules over 3 s windows; aggregator emits one
`HumanState` per second, a `PresenceTransition` only after a change persists 2 s, and one
`PresenceRollup` per minute with `mean_valence=None` when no face frame had affect; the ring buffer
returns frames inside the requested window; `AffectAnalyzer` disabled by config yields
`Expression(conf=0)`.

Acceptance:
- [ ] `VisionService` satisfies `FaceSourcePort` and publishes through `publish_threadsafe`.
- [ ] Face at 15 Hz, pose at 3 Hz, affect at 2 Hz, state at 1 Hz, all from `VisionConfig`.
- [ ] Frames stay in memory; nothing under `data/` receives an image.
- [ ] `identity` is `None` in every `HumanState`.
- [ ] Unit tests run without a camera or weights.

Depends on: WP01.

---

## WP07 Turn-taking and decision gate

Implements A3.7, A2.4, A2.5, `ProposalPort`. Consumes all ports in A3.1.4, `TurnLog`, `PauseLog`,
`ConversationStore`, `ProposalStore`, `PresenceStore` from A3.12.

Files:
- `src/jarvis/turns/__init__.py` (exports `TurnController`), `turn_controller.py`,
  `whisper_log_mel.py`, `smart_turn_model.py`, `face_cues.py`, `face_summary.py`, `fusion_rule.py`,
  `fusion_inputs.py`, `fusion_verdict.py`, `barge_in_detector.py`, `prefetch_policy.py`,
  `proposal_gate.py`, `gate_context.py`, `conversation_clock.py`.
- Tests: `tests/turns/test_whisper_log_mel.py`, `test_smart_turn_model.py`
  (`@pytest.mark.models`: 8 s of silence scores below 0.5 or returns a float in 0..1; a stub ONNX
  session covers the unit path), `test_face_cues.py`, `test_fusion_rule.py`,
  `test_barge_in_detector.py`, `test_prefetch_policy.py`, `test_proposal_gate.py`,
  `test_conversation_clock.py`, `test_turn_controller.py`, and `tests/turns/fakes.py` (fake
  speech input and output, face source, responder, bridge implementing the ports).

Dependencies to add: none beyond D0.

Test strategy: log-mel output shape `(80, 800)` for 8 s, front padding for shorter audio, and parity
with `transformers.WhisperFeatureExtractor` to 1e-3 in a test skipped when `transformers` is
absent; fusion rule table tests for each rule in A3.7.2, including a missing face; gate table tests
for each row of A3.7.6 with a fixed clock; controller scenarios driven by scripted bus events and a
virtual clock: (1) speech, 300 ms silence, `p_audio=0.9`, gaze screen -> commit `confident`, bridge
plays on the bridge lane, responder streams on the answer lane, two `TurnRecord`s written with
`bridge_source="haiku_speculative"`; (2) silence with `p_audio=0.2` -> `user_thinking` -> commit
`hold_expired` at 2.5 s; (3) resume 1 s after commit -> pause marked `committed_then_resumed`,
`responder.interrupt()` and `bridge.cancel()` called; (4) key barge-in during the answer -> stop,
clipped assistant turn with `was_interrupted=True`, state `idle`; (5) `WorkerEvent` done while
answering -> deferred, then accepted 1 s after `idle`, spoken verbatim, turn written with
`end_of_turn_mode="proactive"`; (6) heartbeat proposal during quiet hours -> refused; (7) no turn for
`conversation_idle_s` -> one `ConversationEnded`; (8) `submit_text` -> text turn without bridge.

Acceptance:
- [ ] Every state transition in A3.7.1 is covered by a test.
- [ ] Every pause produces one `PauseRecord` with per-tick inputs.
- [ ] Half-duplex muting follows `is_playing()` with the configured tail.
- [ ] `TurnController` is the only caller of `SpeechOutputPort.say` and `stop` in the codebase.
- [ ] Unit tests use the fakes only.

Depends on: WP01, WP03.

---

## WP08 Brain and personality

Implements A3.8, A3.9, A5.1, A5.2, A5.3 (context side), `ResponderPort`, `BridgePort`. Consumes
`ClaudeGateway` (A3.11), `Retriever`, `TurnLog`, `MemoryRepository`, `ConversationStore`,
`ProposalStore`, `HeartbeatLog` (A3.12), `TaskPort`, `FaceSourcePort`.

Files:
- `src/jarvis/personality/__init__.py` (exports `Personality`), `personality.py`,
  `core_character.py`, `time_sense.py`, `scope_tagger.py`, `self_model.py`, `self_model_block.py`.
- `src/jarvis/brain/__init__.py` (exports `Brain`), `brain.py`, `context_assembler.py`,
  `turn_context.py`, `session_prompt.py`, `task_context.py`, `jarvis_tools.py`,
  `responder_session.py`, `responder.py`, `bridge_validator.py`, `bridge_generator.py`.
- `config/personality/core.md` (from `research/notes/personality.md` B5, with the "Evolving parts"
  section pointing at the memory store), `config/prompts/responder.md`, `config/prompts/bridge.md`.
- Tests: `tests/personality/test_core_character.py`, `test_time_sense.py`, `test_scope_tagger.py`,
  `test_self_model.py`; `tests/brain/test_context_assembler.py`, `test_jarvis_tools.py`,
  `test_responder_session.py`, `test_responder.py`, `test_bridge_validator.py`,
  `test_bridge_generator.py`, `test_live_responder.py` (`@pytest.mark.sdk`: one turn through a real
  Haiku session with an empty temporary memory store; asserts streamed text and a `RunResult`).

Dependencies to add: none.

Test strategy: `TimeSense` renders "3 min 20 s ago", "yesterday 22:40 (20 h 32 min ago)" and the
time band from fixed clocks and a seeded store; `SelfModel` picks style principles, provisional
candidates and stances within the 12-item and 700-token caps; `ContextAssembler.for_turn` emits the
sections of A5.2 in order, omits empty ones, trims memories first at the budget, and reports
`injected_ids`; the session prompt follows A5.1 order; `JarvisTools.start_task` calls
`TaskPort.submit` with the given effort and returns the task id line; `Responder` against
`FakeClaudeGateway` streams deltas, prefixes the bridge sentence, serialises two concurrent
`respond()` calls, rotates its session on `ConversationEnded`, and `interrupt()` reaches the session;
`BridgeValidator` accepts "Right, that is a good one to think through." and rejects sentences with
digits, "yes", "no", "I don't know", "let me check", "um", or more than 12 words;
`BridgeGenerator.take` returns a sentence only while its partial is at most 2.5 s old, and recycles
its session after 25 queries.

Acceptance:
- [ ] Responder options match the A5 responder row (checked through the fake gateway's recorded
      options).
- [ ] Bridge options match the A5 bridge row.
- [ ] The per-turn context and the session prompt match A5.1 and A5.2.
- [ ] The four MCP tools exist with JSON schemas and `readOnlyHint` on `task_status` and
      `recall_deep`.
- [ ] `Brain`, `Responder` and `BridgeGenerator` satisfy their ports.

Depends on: WP01, WP02, WP03.

---

## WP09 Workers

Implements A3.10, A5.3 (worker side), `TaskPort`. Consumes `ClaudeGateway`, `TaskStore`,
`ContextAssembler.for_task` through a callable passed at construction (signature
`Callable[[TaskRequest], Awaitable[TaskContext]]`; `TaskContext` comes from WP08, matched
structurally until WP08 lands).

Files:
- `src/jarvis/workers/__init__.py` (exports `WorkerPool`), `worker_pool.py`, `task_worker.py`,
  `worker_answer.py`, `escalation_request.py`, `escalation_result.py`, `escalation_runner.py`.
- `config/prompts/worker.md`, `config/prompts/escalation.md`.
- Tests: `tests/workers/test_worker_answer.py`, `test_task_worker.py`, `test_escalation_runner.py`,
  `test_worker_pool.py`, `test_live_worker.py` (`@pytest.mark.sdk`: one `low` task asking for the
  title of one AmbiguityWiki page; asserts `sources` lists a path under the wiki).

Dependencies to add: none.

Test strategy: worker options per effort match the A5 worker row; a valid JSON reply yields a
`WorkerAnswer`; an invalid reply triggers exactly one repair query and then a failed task; the pool
runs at most `max_concurrent` tasks, queues the rest, publishes `WorkerEvent`s for queued, running,
done and failed with priorities 3 and 2, persists every status change, refuses when the budget
ledger is at the cap, and `cancel()` interrupts a running session; escalations are stored and
metered under role `escalation`.

Acceptance:
- [ ] `WorkerPool` satisfies `TaskPort`.
- [ ] Each task opens its own session with the requested effort.
- [ ] `WorkerEvent.speech` is the `WorkerAnswer.speech` text, unchanged.
- [ ] Worker sessions are confined to the wiki by `WikiConfinementHook`.

Depends on: WP01, WP02, WP03.

---

## WP10 Sleep agent and lessons consolidator

Implements A3.13, A3.14. Consumes `ClaudeGateway`, `MemoryRepository`, `RevisionLog`, `TurnLog`,
`ConversationStore`, `PresenceStore`, `HeartbeatLog`, `TranscriptRenderer`, `Embedder` (A3.12), and
`WorkerPool.escalate` through a callable
`Callable[[EscalationRequest], Awaitable[EscalationResult]]` (models from WP09, matched structurally
until WP09 lands).

Files:
- `src/jarvis/sleep/__init__.py` (exports `SleepAgent`), `sleep_agent.py`, `ingest_extraction.py`,
  `episode_draft.py`, `fact_draft.py`, `stance_draft.py`, `escalation_draft.py`,
  `memory_ops_batch.py`, `op_decision.py`, `ingest_report.py`.
- `src/jarvis/lessons/__init__.py` (exports `LessonsConsolidator`), `lessons_consolidator.py`,
  `capture_pass.py`, `capture_result.py`, `observation_draft.py`, `rule_label.py`, `retraction.py`,
  `promotion_policy.py`, `stage_change.py`.
- `config/prompts/sleep_ingest.md`, `config/prompts/sleep_ops.md`, `config/prompts/lessons_capture.md`.
- Tests: `tests/sleep/test_ingest_extraction.py`, `test_memory_ops_batch.py`, `test_sleep_agent.py`,
  `test_live_sleep_agent.py` (`@pytest.mark.sdk`: ingests a five-turn synthetic conversation in a
  temporary store and asserts one episode memory); `tests/lessons/test_capture_result.py`,
  `test_promotion_policy.py`, `test_capture_pass.py`, `test_lessons_consolidator.py`,
  `test_live_lessons.py` (`@pytest.mark.sdk`: a conversation containing "stop summarising what you
  just said" yields one explicit candidate).

Dependencies to add: none.

Test strategy: against `FakeClaudeGateway` and a temporary store with `FakeEmbedder`: a scripted
extraction with one new fact and one fact near an existing memory produces a direct `add` and a
query-2 decision applied as `update` (old row archived, `supersedes_id` set); a stance draft moving
confidence by 0.4 is clamped to 0.2, and one without a new evidence ref keeps its confidence; an
escalation draft calls the escalation callable and stores a `reflection`; the pass sets
`ingested_ts` and marks heartbeat rows ingested; a budget-refused pass leaves the conversation
uningested. Lessons: the worked example of `research/notes/personality.md` B8.6 steps 1 to 4 replays
as scripted capture results over a virtual clock and ends with a principle, the expected revision
rows (`create`, `promote`) and counters; a retraction retires the rule; `PromotionPolicy` table tests
cover the explicit-promotion rule and the `harmful >= helpful + 3` demotion; both passes start from
one `ConversationEnded` and run concurrently.

Acceptance:
- [ ] The sleep agent writes only through `MemoryRepository.apply(author="sleep_agent")` and never
      writes kinds preference or lesson.
- [ ] The consolidator writes only through `MemoryRepository.apply(author="lessons")` and appends a
      `PrincipleRevision` for every stage change.
- [ ] Both passes use role options from the A5 table (Sonnet; effort medium and low).
- [ ] Every escalation is visible in `worker_tasks` and `sdk_runs`.

Depends on: WP01, WP02, WP03.

---

## WP11 Heartbeat

Implements A3.15. Consumes `ClaudeGateway`, `HeartbeatLog`, `TurnLog` (A3.12), `ProposalPort`,
`FaceSourcePort`.

Files:
- `src/jarvis/heartbeat/__init__.py` (exports `Heartbeat`), `heartbeat.py`, `quiet_hours.py`,
  `admission.py`, `admission_policy.py`, `wiki_picker.py`, `heartbeat_outcome.py`,
  `wiki_read_tick.py`.
- `config/prompts/heartbeat_wiki.md`.
- Tests: `tests/heartbeat/test_quiet_hours.py`, `test_admission_policy.py`, `test_wiki_picker.py`
  (temporary directory tree as the wiki), `test_wiki_read_tick.py`, `test_heartbeat.py`,
  `test_live_heartbeat.py` (`@pytest.mark.sdk`: one tick on one real wiki page; asserts a valid
  `HeartbeatOutcome` and a cost under `max_budget_usd`).

Dependencies to add: none.

Test strategy: quiet hours across midnight (23:00 to 08:00) and at the edges; admission table tests
for each rule in A3.15 including backoff doubling to 4x and reset on `ConversationEnded`; the picker
returns the least recently read page and skips pages read within 72 h; a `QUIET` reply yields a
quiet outcome with one model call; a finding with importance 8 and `worth_saying` calls
`propose_speech` with priority 1 and an instruction; a finding with importance 5 stays in the log only; tick
options match the A5 heartbeat row, including `ToolBudgetHook(cap=4)`.

Acceptance:
- [ ] Admission runs in code before any session opens.
- [ ] Every tick writes one `heartbeat_log` row and one `sdk_runs` row with role `heartbeat`.
- [ ] The heartbeat writes nothing to `memories`.
- [ ] A tick never runs while `ConversationClock` has an open conversation.

Depends on: WP01, WP02, WP03.

---

## WP12 Integration, terminal UI and CLI

Implements A3.16, A3.17, A2.1 start and stop order. Consumes every package.

Files:
- `src/jarvis/ui/__init__.py` (exports `TerminalUI`), `terminal_ui.py`, `status_line.py`,
  `transcript_printer.py`.
- `src/jarvis/app/__init__.py` (exports `JarvisApp`), `jarvis_app.py`, `preflight.py`,
  `model_fetcher.py`.
- `src/jarvis/cli.py` (rewritten: `argparse` with `--text`, `--no-camera`, `--no-heartbeat`,
  `--config`, `--data-dir`, and the `fetch-models` subcommand; `main(argv: list[str] | None = None)
  -> int`), loguru sink to `data/logs/jarvis.log`.
- Tests: `tests/ui/test_status_line.py`, `test_transcript_printer.py`, `test_terminal_ui.py`
  (prompt_toolkit `create_pipe_input` and `DummyOutput`); `tests/app/test_preflight.py`,
  `test_model_fetcher.py` (patched `snapshot_download`), `test_jarvis_app.py`;
  `tests/test_cli.py` (rewritten); `tests/app/test_live_text_mode.py` (`@pytest.mark.sdk`: runs
  `jarvis --text` with piped input "What time is it?" then EOF against a temporary data dir and
  asserts a printed reply and one conversation row).

Dependencies to add: none beyond D0.

Test strategy: `JarvisApp` in text mode with `FakeClaudeGateway`, `FakeEmbedder` and a temporary data
dir: typing a line produces a user turn, a responder reply printed through `TextSpeechOutput`, an
assistant turn, and on EOF a `ConversationEnded` followed by both maintenance passes within the
timeout; a scripted `start_task` tool call produces a worker task whose `WorkerEvent` speech prints
after the reply; `Preflight` reports `ANTHROPIC_API_KEY` when set in a monkeypatched environment
and reports missing weights for voice mode; the CLI parses every flag; `--help` exits 0.

Acceptance:
- [ ] `uv run jarvis --text` starts the brain without audio and video and answers typed input.
- [ ] `uv run jarvis` starts voice mode in the A2.1 order and shuts down in reverse on Ctrl-D or
      Ctrl-C (checked by Denis on hardware; the automated test covers wiring with fakes).
- [ ] An empty Enter during playback stops speech.
- [ ] `uv run jarvis fetch-models` downloads every file in A4.1 into `models/`.
- [ ] The status line shows turn state, presence, running tasks and today's spend.

Depends on: WP01 to WP11.

---

## Phase 2

Deferred out of the thin slice, roughly in priority order:

1. Echo cancellation through macOS voice processing (one `AVAudioEngine` with
   `setVoiceProcessingEnabled_error_`, TTS on an `AVAudioPlayerNode`), then voice barge-in on by
   default; false-interruption resume (2 s); backchannel filtering with
   `pipecat-ai/backchannel-detector`.
2. Sleep agent nightly (03:30) and weekly cycles: day summaries, dedup and merge, reflections,
   anticipations, decay and archive, link downscaling, faithfulness check.
3. Lessons consolidator nightly (03:40, Sonnet medium) and weekly (Sunday 04:30) passes: inferred
   clustering, generalised principle text, rewording with contrastive examples, merge and split,
   questions to Denis; verify pass; `principles.md` export and hand-edit import.
4. Scene vision through Claude: on request or on a scene change, several frames sent to an Opus
   worker; a MobileCLIP-S0 or SigLIP base encoder (hundreds of MB) embedding frames for scene-change
   gating and environment tags.
5. Owner identity with InsightFace `buffalo_s`, after a storage decision for the embedding that
   respects the Keychain rule.
6. Laya fine-tune with RLCD on the logged pauses, ONNX int8 export, temperature refit, and a local
   `turn_state` score in the fusion rule's `p_text` slot; evaluation of hosted Jev.
7. Text end-of-utterance score, speculative responder start at the first confident fusion tick, and
   a warm pool of pre-connected worker clients.
8. Heartbeat tick types `reflect`, `web_read` and `glance`, a curiosity queue, greeting on first
   sighting of the day, "while you were out" summaries, mood state.
9. Kokoro MLX and Kyutai TTS (Python 3.12 side environment) as selectable engines; mlx-whisper small
   as a selectable STT; wake word.
10. Weekly stability probes against `core.md`; stance staleness classes in the time block;
    `PreCompact` memory flush; Qwen3-Embedding-0.6B upgrade if German recall needs it; launchd
    service.

### Phase 2 additions from the agent-harness study (research/notes/agent_harnesses.md)
- Weekly sleep pass: deterministic stale and archive transitions first, Claude consolidation second, with a snapshot before rewrites and a dry-run report (Hermes curator).
- Lessons consolidator: `principle_revisions` rows carry a before-hash, and a rollback command restores any earlier version.
- Procedure memories: class-level playbooks with a usage sidecar and a replay gate before a revised procedure replaces the old one (SkillGLoW).
- Retriever: heartbeat-sourced memories rank below conversation-sourced ones (Hermes session search).
