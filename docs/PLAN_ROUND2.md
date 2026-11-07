# Jarvis round 2 implementation plan

Round 2 turns Denis's first hands-on test into eleven work packages (WP13 to WP23) in five waves:
ten from the round's scope and WP23, the brain-view interface Denis added. Contracts referenced as
"A3.7" point to section 3.7 of `docs/ARCHITECTURE.md`, which describes the system after this round.
Decisions D-017 to D-037 in `docs/DECISIONS.md` record the choices. The scope comes from
`.claude/memory/project-jarvis-round2.md`; the research comes from
`research/notes/turn_taking_v2.md`, `memory_v2.md`, `lexicon.md`, `polish.md`, `personality.md`,
`personality_v2.md` (Ethos-2) and `ui.md` (Atelier).

## Rules for every work package

Each implementation brief carries the safety rules of `CLAUDE.md` and `research/PROGRESS.md`
verbatim, plus these:

- Load the `coding-skill`. File changes go through Read, Write and Edit.
- A package creates and changes only the files it lists, plus fixtures under its own
  `tests/<component>/`. `config/jarvis.yaml`, `pyproject.toml`, `uv.lock`, the contract models and
  `tests/fakes/` belong to WP13 and the orchestrator; any other package that needs a change there
  reports it.
- Each prompt file has exactly one owning package. That package writes the prompt's content and its
  `{owner}` placeholders, and reads it through `PromptLibrary` (A3.9).
- Unit tests use synthetic audio (numpy sine, noise, silence), token lists, temporary SQLite files,
  `FakeEmbedder` and `FakeClaudeGateway`. Nothing in `tests/` opens the camera, the microphone or
  the speakers, or calls Claude. Tests that need downloaded weights carry `@pytest.mark.models`; a
  live Claude call carries `@pytest.mark.sdk`; both stay deselected by default. Each package that
  opens an SDK session ships exactly one optional `@pytest.mark.sdk` test.
- The live database `data/jarvis.db` is user data. Tests copy nothing from it and open it nowhere;
  migration tests build a version-1 database from the round-1 schema in a temporary directory.
- Done means: `uv run ruff check src tests` is clean, `uv run pytest -q` is green, every acceptance
  box is ticked with evidence, and `docs/ARCHITECTURE.md` matches the code for the package's
  sections (the package reports drift; the orchestrator edits the document).
- Stop condition, verbatim from the coding skill, applying to every package below:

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

  Scope: a stop anywhere inside a package stops that whole package, since its files share
  contracts. Packages in one wave touch disjoint files, so a stop in one leaves the others running.
  A stop in WP13 or WP14 holds every later wave, since every later package builds on them.

## Dependency step D1 (orchestrator, before wave 2)

```
uv add "rapidfuzz==3.14.6" "scikit-learn==1.9.1" "librosa==1.0.0"
```

scikit-learn 1.9.1 and librosa 1.0.0 are already in `uv.lock` as transitive dependencies; the
command makes them direct, because WP16 imports them. rapidfuzz is new (D-035). No Homebrew step.
Echo cancellation (`livekit`) is phase 2b and is absent from this round.

## Waves

| Wave | Packages | Starts when |
|---|---|---|
| 1 | WP13 Contracts, configuration, wiki reader, prompt library; WP14 Schema migration and memory stores | now; WP14 codes against the contract fields listed in WP13 and merges after it |
| 2 | WP15 Audio input and lexicon; WP16 End of turn v2; WP17 Task state, faithfulness and notes in the conversation-end passes; WP18 Speech output and terminal UI | wave 1 merged, D1 run |
| 3 | WP19 Gists, heartbeat and maintenance schedule; WP20 Evolving character; WP21 Brain and personality assembly | wave 2 merged |
| 4 | WP22 Integration, CLI, README and repository hygiene | waves 1 to 3 merged |
| 5 | WP23 Brain-view interface | WP22 merged and `research/notes/ui.md` posted; its new event types merged into the contracts |

At most four agents run at once (PROGRESS.md usage note).

---

## WP13 Contracts, configuration, wiki reader, prompt library

Implements A3.1, A3.3, A3.9 (`PromptLibrary`, `CoreCharacter`), A3.19. Consumes nothing new.

Files to change:
- `src/jarvis/contracts/literals.py`: `MemoryKind` gains `gist`, `note`; `Role` gains
  `sleep_light`, `verifier`, `personality`, `probe`; new `MemoryAuthor =
  Literal["sleep_agent", "lessons", "responder"]`, `TokenClass`, `HoldReason`, `EotMode`,
  `LexiconState`, `AliasState`, `TraitFamily`, `Feeling`, `HumourType` (values in A3.1.1).
- `src/jarvis/contracts/records/`: `memory_op.py` (`op` gains `annotate`), `turn_record.py`
  (`utterance_id: str | None = None`, `raw_text: str | None = None`, `corrections:
  list[Correction] = []`, `humour_types: list[HumourType] = []`), `pause_record.py` (`mode: EotMode
  = "normal"`, `rule_version: str = "fusion-1"`, `audio_path: str | None = None`, `censored: bool =
  False`), `heartbeat_record.py` (`gist: GistDraft | None = None`, `gist_ingested: bool = False`,
  `prediction_id: str | None = None`, `appraisal_id: str | None = None`), `worker_task_record.py`
  (`gisted_ts: float | None = None`), `__init__.py`.
- `src/jarvis/contracts/events/partial_transcript.py` (`tokens: list[Token] = []`),
  `final_transcript.py` (`raw_text: str`, `tokens: list[Token]`, `corrections: list[Correction]`),
  `__init__.py`; `src/jarvis/contracts/__init__.py`.
- `src/jarvis/config/`: `jarvis_config.py` (sections `owner`, `lexicon`, `sleep`, `character`),
  `turns_config.py` (field `eot: EotConfig`), `tts_config.py` (`frames_after_eos: int | None`),
  `memory_config.py` (gist fields), `heartbeat_config.py` (`presence_window_min`),
  `responder_config.py` unchanged in shape, `__init__.py`.
- `config/jarvis.yaml`: every new key with the values in A3.3; `vision.enabled: false`;
  `responder.context_budget_tokens: 1730`; `responder.session_prompt_budget_tokens: 4500`; new roles
  in `claude.roles` and `budget.daily_usd`.
- `src/jarvis/personality/core_character.py`: `sections(titles: list[str]) -> str`.
- `tests/fakes/fake_gateway.py`, `tests/fakes/fake_embedder.py`: accept the new roles.

Files to create:
- `src/jarvis/contracts/records/token.py`, `correction.py`, `turn_view.py`, `gist_draft.py`,
  `wiki_page.py`, `lexicon_term.py`, `lexicon_alias.py`, `lexicon_revision.py`,
  `appraisal_draft.py`, `prediction_draft.py`, `prediction_grade.py`, `appraisal.py`,
  `prediction.py`, `turn_signal.py`, `humour_attempt.py`, `trait.py`, `trait_revision.py`,
  `personality_version.py` (the last seven field for field with the tables of
  personality_v2.md R3, R4 and A4.2).
- Event types named by Atelier (`research/notes/ui.md`) for WP23, when it reports before WP13
  merges; otherwise they join the contracts in a short orchestrator step before wave 5.
- `src/jarvis/config/owner_config.py`, `eot_config.py`, `lexicon_config.py`, `sleep_config.py`,
  `character_config.py` (the `character:` block of personality_v2.md R6 verbatim, plus
  `constitution_sections`, `seed_section`, `seed_strength`, `weekly_at`, `probe_gates`).
- `src/jarvis/contracts/ports/responder_port.py`: `last_humour_types` property.
- `src/jarvis/wiki/__init__.py` (exports `WikiReader`), `wiki_reader.py`, `front_matter.py` (pure
  functions).
- `src/jarvis/personality/prompt_library.py`.
- Tests: `tests/contracts/test_records.py` and `test_events.py` (extended),
  `tests/config/test_jarvis_config.py` (extended; expected wiki values built from a `tmp_path`
  wiki and an override file), `tests/wiki/test_wiki_reader.py`, `tests/wiki/test_front_matter.py`,
  `tests/personality/test_prompt_library.py`, `tests/personality/test_core_character.py`
  (extended).

Contracts (A3.1.2 holds every field):
- `Token(text, start_ts, end_ts, confidence)`; `Correction(raw_span, term, term_id,
  alias_id: str | None, method: Literal["alias", "fuzzy"], cost, start_ts, end_ts)`;
  `TurnView(state, p_end: float | None, hold_reason: HoldReason | None, held_since_ts: float |
  None)`; `GistDraft(text, cues, relation, concept_slugs)`; `WikiPage(path, section, level:
  Literal["concept", "source", "other"], title, authors, year, tags, links, sha256, text)`.
- `WikiReader(wiki_dir: Path, sections: list[str])`: `pages() -> list[str]` (relative paths of
  `*.md` outside hidden directories), `read(path: str) -> WikiPage` (opens the file read-only after
  checking its real path lies inside a section's real path; front matter parsed by
  `front_matter.parse(text) -> tuple[dict, str]`, `[[links]]` by `front_matter.links(text)`),
  `digest(path: str) -> str` (SHA-256 of the bytes).
- `PromptLibrary(prompts_dir: Path, run_dir: Path, owner: str)`: `text(name) -> str` returns
  `<prompts_dir>/<name>.md` with every `{owner}` replaced by `owner` through `str.replace`;
  `file(name) -> Path` writes that text to `<run_dir>/prompts/<name>.md` and returns the absolute
  path.
- `CoreCharacter.sections(titles)` returns the bodies of the named `## ` sections, each with its
  heading, in file order.

Tests: round-trip of every new and changed model; old `TurnRecord` and `PauseRecord` JSON without
the new fields validates with their defaults; `JarvisConfig.load` reads the new defaults and an
override that sets `owner.name`; `WikiReader.read` parses the front matter of a fixture source page
(title, authors, year, tags), classifies `*/wiki/concepts/*.md` as `concept` and
`*/wiki/sources/*.md` as `source`, and raises `ValueError` for a path that resolves outside the
sections (a `..` path and a symlink fixture); `PromptLibrary` substitutes `{owner}`, leaves JSON
braces untouched, and writes the rendered file.

Acceptance:
- [ ] Every model and literal in A3.1 exists with the listed fields and defaults.
- [ ] `config/jarvis.yaml` loads and holds every key of A3.3.
- [ ] `WikiReader` opens files with mode `"r"` only and refuses every path outside the sections.
- [ ] Suite green, ruff clean.

Depends on: nothing.

---

## WP14 Schema migration and memory stores

Implements A3.12 (database, migration, repository, stores) and A4.2. Consumes WP13 contracts.

Files to change: `src/jarvis/memory/schema.sql`, `database.py`, `memory_repository.py`,
`memory_store.py`, `pass_scope.py`, `turn_log.py`, `pause_log.py`, `heartbeat_log.py`,
`task_store.py`, `scoring.py`.

Files to create: `src/jarvis/memory/migrator.py`, `lexicon_store.py`, `personality_store.py`,
`migration_error.py`.
Tests: `tests/memory/test_migrator.py`, `test_lexicon_store.py`, `test_personality_store.py`, and
extensions of
`test_database.py`, `test_memory_repository.py`, `test_memory_store.py`, `test_turn_log.py`,
`test_pause_log.py`, `test_heartbeat_log.py`, `test_task_store.py`.

Contracts:
- `Database.open(path, backups_dir)`. `_connect` loads sqlite-vec, then runs
  `Migrator(connection, path, backups_dir).run()`, then `executescript(SCHEMA)`, then sets
  `PRAGMA user_version = 2`.
- `Migrator.run()`: with `user_version = 0` and a `memories` table present, it takes a snapshot
  through `sqlite3.Connection.backup` into `<backups_dir>/jarvis-v1-<UTC %Y%m%dT%H%M%SZ>.db`,
  checks that the snapshot's row count of every table equals the source's, then runs the SQLite
  table-rebuild procedure (sqlite.org/lang_altertable.html, section 7) for `memories`:
  `PRAGMA foreign_keys = OFF`, `BEGIN`, create `memories_v2` with the widened kind CHECK, copy
  every row with its `rowid`, compare counts, drop `memories`, rename, recreate
  `memories_kind_status_ts`, `PRAGMA foreign_key_check` empty, the FTS5 `integrity-check` command
  on `memory_fts`, then the `ALTER TABLE ... ADD COLUMN` statements of A4.2, `COMMIT`,
  `PRAGMA foreign_keys = ON`. Any mismatch rolls back and raises `MigrationError` naming the table
  and both counts; the snapshot stays. A database with `user_version = 2` is left as it is.
- `MemoryRepository.apply(ops, author: MemoryAuthor, run_id, vectors: np.ndarray | None = None)`:
  `vectors` holds one row per `add` and `update` op in order; with `vectors` given, `apply` calls
  the embedder for none of them. `OWNERSHIP`: `lessons` {preference, lesson}, `responder` {note},
  `sleep_agent` every other kind. Author `responder` may send only
  `add`. `annotate` merges `op.attrs` restricted to `ANNOTATE_KEYS` (A3.12) into the target in
  place, under the same ownership check, with no new row and no embedding; the read-back checks
  the merged keys.
- `MemoryRepository.gists_due(now) -> list[Memory]` (active gists with `attrs.next_review_ts <=
  now`), `active_gist(page) -> Memory | None`.
- `MemoryStore.pass_scope(conversation_id: str | None, marker: Literal["ingested", "captured"] |
  None, kv: dict[str, str] | None = None)`: on a clean exit it stamps the conversation marker when
  given and writes each `kv` pair, in the pass's transaction. `PassScope` gains `annotate` through
  `apply`, `lexicon` (the `LexiconStore`), `kv_set`, `mark_gists_ingested(tick_ids)` and
  `mark_task_gisted(task_id)`.
- `LexiconStore`: `terms(person_id, states) -> list[LexiconTerm]`, `aliases(person_id, states) ->
  list[LexiconAlias]`, `upsert_term`, `upsert_alias`, `append_revision(LexiconRevision)`,
  `record_hits(term_ids)`, `mark_undone(event_ids)`.
- `TurnLog.append` writes `utterance_id` and `raw_text`, one `lexicon_events` row per correction
  and one `humour_attempts` row per humour type, in the turn's transaction; `conversation`,
  `recent` and `get(turn_id)` read both back.
- `schema.sql` holds every version-2 table of A4.2: the lexicon tables, the personality tables of
  personality_v2.md R3 and R4 verbatim (`turn_signals.turn_id` referencing `turns`) and
  `humour_attempts`. `PersonalityStore` (A3.12) is the single access path to the personality
  tables; `PassScope.personality` exposes it inside a pass. `TurnLog.since(ts, channel="voice", speaker="user")` lists turns after `ts`.
- `PauseLog.append` writes `mode`, `rule_version`, `audio_path`, `censored`; `PauseLog.all(mode=None)`
  returns every pause for the calibrator.
- `HeartbeatLog`: `append` stores `gist`; `pending_gists() -> list[HeartbeatRecord]`;
  `mark_gists_ingested(ids)`.
- `TaskStore`: `for_conversation(conversation_id, start_ts, end_ts)` returns the tasks of the
  conversation plus those finished inside its time span; `finished_since(ts)`;
  `ungisted_done() -> list[WorkerTaskRecord]`; `mark_gisted(task_id)`.
- `scoring.KIND_WEIGHTS`: `note` 1.2, `gist` 1.0.

Tests: a version-1 database built in `tmp_path` from the round-1 `schema.sql` (kept as a test
fixture string), filled with one row per table including principle revisions that reference
memories and memories with FTS rows, migrates to version 2 with equal counts, the same rowids, a
clean FTS `integrity-check`, a working `memory_fts` match on an old row, and one snapshot file
whose counts equal the source; a second open leaves the file and the backups directory unchanged;
an injected count mismatch raises `MigrationError` and leaves the database at version 1; a fresh
database is created at version 2 with no snapshot. Repository: `responder` adds a `note` and is
refused an `update`, an `archive` and any other kind; `PersonalityStore` round-trips one row of
each personality table and appends a revision with its before-hash; `annotate`
merges allowed keys, refuses other keys and other authors' rows, and leaves the row count and
`memory_vec` unchanged; `apply` with `vectors` makes zero embedder calls (counting
`FakeEmbedder`). `pass_scope` writes its `kv` pairs and rolls them back on a raise. Turn log
round-trips corrections through `lexicon_events`.

Acceptance:
- [ ] Every row of a version-1 database survives the migration, with rowids, FTS and links intact.
- [ ] A snapshot exists in `data/backups/` before the first schema change, verified by row counts.
- [ ] The ownership table and the add-only rule for `responder` hold under test.
- [ ] Suite green, ruff clean.

Depends on: WP13 (merge order).

---

## WP15 Audio input and lexicon

Implements A3.4 (tokens, punctuation timing, per-block mute, lexicon pass in `flush`) and A3.18.
Consumes WP13 contracts, WP14 `LexiconStore`, `TurnLog`, `PassScope`, `WikiReader`,
`PromptLibrary`, `ClaudeGateway`.

Files to change: `src/jarvis/audio/words.py`, `streaming_transcriber.py`, `speech_input.py`.
Files to create: `src/jarvis/lexicon/__init__.py` (exports `Lexicon`), `lexicon.py`,
`lexicon_matcher.py`, `phonetic_key.py`, `ordinary_words.py`, `alias_guard.py`, `lexicon_seed.py`,
`wiki_harvest.py`, `lexicon_curator.py`, `curation_decision.py`, `curation_batch.py`;
`config/lexicon.yaml`; `config/prompts/lexicon_curate.md`.
Tests: `tests/audio/test_words.py`, `test_streaming_transcriber.py`, `test_speech_input.py`
(extended); `tests/lexicon/test_lexicon_matcher.py`, `test_phonetic_key.py`,
`test_ordinary_words.py`, `test_alias_guard.py`, `test_lexicon_seed.py`, `test_wiki_harvest.py`,
`test_lexicon_curator.py`, `test_lexicon.py`, `test_live_lexicon_curator.py` (`@pytest.mark.sdk`).

Contracts:
- `words_from_tokens` builds each `Word` from its letter tokens; a token of punctuation only joins
  the word's text and leaves its `end_ts` unchanged. `tokens_from_aligned(tokens, origin_ts) ->
  list[Token]` keeps every Parakeet token with its confidence.
- `StreamingTranscriber` publishes partial tokens and returns finals with `raw_text`, `tokens` and
  `mean_confidence` (mean token confidence). Greedy decoding stays the only decoder.
- `SpeechInput(config, models_dir, bus, lexicon: LexiconMatcher, playing: Callable[[], bool])`.
  `_process` drops a block while `set_muted(True)` holds or `playing()` returns true; the first
  dropped block abandons an utterance that is open at that moment. `flush()` awaits the batch final,
  runs `lexicon.correct(final)` on the loop, publishes the corrected `FinalTranscript` (`text`
  corrected, `raw_text` raw, `corrections` listed) and returns it.
- `LexiconMatcher.correct(final) -> FinalTranscript` follows A3.18.2 exactly; `load(terms, aliases)`
  swaps its snapshot; matching skips filler tokens and leaves their timestamps.
- `Lexicon(store, reader, gateway, prompts, config)` composes the matcher, seed, harvest and
  curator: `start()` loads the seed and the snapshot; `correct_now(heard, meant, turn_id)` serves
  the `lexicon_correct` tool; `curate()` is the light-pass job; `harvest()` is the daily job.
- `LexiconCurator.run()` follows A3.18.4: code selects evidence spans from voice turns after
  `kv['lexicon.through_ts']`; one Sonnet low query (role `sleep_light`, tools none, `max_turns=1`,
  `max_budget_usd=0.05`) returns a `CurationBatch` of `CurationDecision`s; code applies
  `AliasGuard`, the acceptance rule and the retirement rule, then commits terms, aliases, revisions
  and the new watermark in one `pass_scope(None, None, kv=...)`, and reloads the matcher.

Tests: the punctuation fixture of turn_taking_v2.md 2.1 ("question" ends at 2.24 s, "." at
3.76 s) gives a last word ending at 2.24 s; a dropped block during playback abandons an open
utterance and a block after playback opens a fresh one; the matcher reproduces lexicon.md 4.3
behaviour on recorded greedy strings (fixtures transcribed from lexicon.md 4.2 into text, so no
audio is needed): "Jilbo" to Gilboa, "Klibinov" to Klibanoff, "Jervis" to Jarvis, "JavaScript" and
the ten control sentences unchanged, "um" and "uh" untouched; a known wiki term ("Mukherjee") is
protected; a blocked alias protects its span; `AliasGuard` refuses single ordinary words, fillers,
spans under 3 letters or over 3 words, normalised Levenshtein above 0.65, a span equal to another
term, and a span the owner typed in a text turn; the curator turns two scripted decisions from two
conversations into an active alias, one explicit correction into an active alias at once, two
undos into a retired alias, and a decision whose canonical spelling appears in no authoritative
source into no write; the matcher's median time on 200 active entries stays under 5 ms on
synthetic transcripts.

Acceptance:
- [ ] Partials reach the bus raw, with tokens; finals carry raw text, tokens and corrections.
- [ ] Every guard of A3.18.5 has a refusing test case.
- [ ] Canonical entries come only from the sources listed in A3.18.3.
- [ ] Suite green, ruff clean.

Depends on: WP13, WP14, D1.

---

## WP16 End of turn v2

Implements A3.7. Consumes WP13 contracts and config, WP14 `PauseLog`.

Files to change: `src/jarvis/turns/turn_controller.py`.
Files to create: `src/jarvis/turns/end_of_turn_policy.py`, `turn_features.py`,
`feature_extractor.py`, `token_classifier.py`, `prosody_meter.py`, `turn_calibration.py`,
`turn_calibrator.py`, `pause_audio_store.py`, `pause_replay.py`, `eot_verdict.py`.
`fusion_rule.py`, `fusion_inputs.py`, `fusion_verdict.py`, `face_cues.py` and `face_summary.py`
stay as they are and serve as the replay baseline.
Tests: `tests/turns/test_end_of_turn_policy.py`, `test_feature_extractor.py`,
`test_token_classifier.py`, `test_prosody_meter.py`, `test_turn_calibrator.py`,
`test_pause_audio_store.py`, `test_pause_replay.py`, and `test_turn_controller.py` (rewritten
scenarios); `tests/turns/fakes.py` extended.

Contracts:
- `TokenClassifier(config.eot.hold_words).classify(tokens) -> TokenClass` on the last token with
  punctuation stripped; a final `?` token gives `question`, a final `.` or `!` gives `period`.
- `FeatureExtractor.at_onset(tokens, audio, vad_stop_ts) -> TurnFeatures` computes the R3 features
  of turn_taking_v2.md once per pause; `ProsodyMeter` runs `librosa.pyin` and the RMS split on a
  worker thread and is warmed at start-up.
- `EndOfTurnPolicy(eot: EotConfig, calibration: TurnCalibration | None).decide(features, p_audio,
  silence_ms, state) -> EotVerdict(action, mode, p_end, required_ms, hold_reason)` implements
  A3.7.2 exactly, including its worked start-value examples; pause labels and audio follow A3.7.3.
- `TurnController`: silence is clocked from the VAD stop alone; `view -> TurnView`; a speech start
  within `resume_window_ms` of a commit, in any state, stops the bridge and the answer, interrupts
  the responder and marks the pause `committed_then_resumed`; a pause whose post-commit window met
  the mute before `resume_window_ms` is stored `censored=True`; the assistant `TurnRecord` carries
  `responder.last_humour_types`; in `patient` mode the controller
  commits only at `patient_commit_ms` with mode `late_commit`; every pause stores `rule_version`
  and, when `store_audio` is on, its audio through `PauseAudioStore`.
- `TurnCalibrator(pauses, eot, path).run() -> CalibrationReport` fits and writes
  `data/turn_calibration.json` as A3.7.4 states; `PauseReplay.compare(pauses) -> ReplayReport`
  scores the `FusionRule` baseline and the policy.

Tests (virtual clock, scripted bus events, fake Smart Turn): "answers and" with `p_audio=0.96`
holds to `t_hold_ms` and commits there as `hold_expired`; "is, um" holds; "Hi there." with
`p_audio=0.96` waits at least `t_min_ms` and a resume at 540 ms of silence keeps the turn open with
no commit; a question with `p_audio=0.95` commits by `t_min_ms`; a late partial that moves word
times leaves `silence_ms` monotonic; a speech start 300 ms after a commit during `bridge_speaking`
stops the bridge and marks `committed_then_resumed`; a commit followed by the mute 200 ms later
stores `censored=True`; patient mode commits at 3,000 ms; the calibrator on a synthetic log of 200
pauses with a known resume distribution moves each threshold by at most 150 ms, stays inside its
bounds, and writes nothing below 150 pauses or 20 resumes; `PauseAudioStore` keeps at most the cap
and deletes the oldest of its own files.

Acceptance:
- [ ] Every row of A3.7.2 and every state transition of A3.7.1 has a test.
- [ ] Prompts carry no timing logic; every threshold is a config value or a calibrated value inside
      its bound.
- [ ] `TurnController` stays the only caller of `say` and `stop`.
- [ ] Suite green, ruff clean.

Depends on: WP13, WP14, D1.

---

## WP17 Task state, faithfulness and notes in the conversation-end passes

Implements A3.13.1 to A3.13.3 and A3.14 changes. Consumes WP13, WP14, `PromptLibrary`.

Files to change: `src/jarvis/memory/transcript_renderer.py`, `src/jarvis/sleep/sleep_agent.py`,
`fact_draft.py`, `episode_draft.py`, `src/jarvis/lessons/lessons_consolidator.py`,
`capture_pass.py`, `observation_draft.py`; `config/prompts/sleep_ingest.md`, `sleep_ops.md`,
`lessons_capture.md`.
Files to create: `src/jarvis/sleep/sentence_checker.py`, `sentence_verdict.py`,
`sentence_verdicts.py`, `task_state_guard.py`, `episode_reconciler.py`;
`config/prompts/sentence_check.md`.
Tests: `tests/memory/test_transcript_renderer.py`, `tests/sleep/test_sentence_checker.py`,
`test_task_state_guard.py`, `test_episode_reconciler.py`, `test_sleep_agent.py` (extended),
`tests/lessons/test_lessons_consolidator.py` (extended), `tests/sleep/test_live_sentence_checker.py`
(`@pytest.mark.sdk`).

Contracts:
- `TranscriptRenderer.render(turns, tasks: list[WorkerTaskRecord] = [], with_ids=True)` prints a
  delivered task answer as `[T-…] assistant (delivered answer of task K-…): …` and, after the user
  turn that started a task, `    started task K-… (effort medium): <question>`.
- `SentenceChecker(gateway, prompts).check(sentences: list[str], evidence: str, rule: str, job_id)
  -> list[SentenceVerdict]`: one Haiku query, role `verifier`, effort low, tools none,
  `max_turns=1`, `max_budget_usd=0.02`; `SentenceVerdict(index, supported, evidence)`.
- `TaskStateGuard.fails(sentence, tasks) -> bool`: with every task of the conversation done or
  cancelled, a sentence matching the regex of A3.13.2 and a task word fails.
- `SleepAgent.ingest` adds the task records block and the conversation's notes to query 1, sets
  `attrs.task_ids` and `attrs.open_task_ids` from the records, runs the guard and the
  `SentenceChecker` on the episode and every fact before the commit, drops unsupported sentences
  and facts, links each note to the fact derived from it (`generalised_as`), and computes every
  vector before `pass_scope`.
- `EpisodeReconciler.run()` (a long-pass job): for each active episode with `worker_tasks` rows
  and no `attrs.reconciled_ts`, it checks the episode against the records and writes an `update`
  with `attrs.corrected_reason="task_state"` for an unsupported sentence, or an `annotate` of
  `reconciled_ts`, under run id `reconcile-<date>`.
- `LessonsConsolidator.capture` reads the conversation's notes with `about` in {preference,
  correction}, writes each as an explicit observation with the note's quote, links
  `note -> observation` (`generalised_as`), and skips a turn that already has a note-derived
  observation.
- `SleepAgent.run` and `LessonsConsolidator.run` (bus subscriptions) are removed;
  `MaintenanceRunner` (WP19) calls `ingest` and `capture`.

Tests: the C-…TIDE fixture of memory_v2.md A6 (eight turns, two tasks done inside the
conversation) renders with both delivery markers and both task starts, and the pass stores an
episode with `open_task_ids == []` and without the scripted "still open" sentence (dropped by the
guard with zero verifier calls); a fact the scripted verifier marks unsupported is absent from the
commit; the stale-episode fixture "Two queued research tasks … are still open" is superseded by
`EpisodeReconciler` with `corrected_reason="task_state"`, and a second run makes no Claude call; a
`fact` note and a `preference` note from one conversation become a fact (sleep) and an explicit
observation (lessons) with their links; the ingest makes zero embedder calls inside `pass_scope`.

Acceptance:
- [ ] Task state in every stored episode equals the code-computed state from `worker_tasks`.
- [ ] The faithfulness check runs before every ingest commit.
- [ ] The stale episode M-01ARZ3NDEKTSV4RRFFQ69G5FAV is corrected by the first long pass after
      deployment (checked by the orchestrator against a copy of the snapshot, never the live file).
- [ ] Suite green, ruff clean.

Depends on: WP13, WP14.

---


Orchestrator addition to WP17: the faithfulness check also runs once over every existing active episode memory at the first long pass after this package lands, against the stored turns and worker_tasks records, and supersedes each episode with a claim that the records contradict. This covers the task-status episode and the episode that states a request "stays open for routing". Test with two seeded stale episodes.

## WP18 Speech output and terminal UI

Implements A3.5 and A3.16. Consumes WP13 (`TurnView`, `TtsConfig.frames_after_eos`).

Files to change: `src/jarvis/speech/clause_splitter.py`, `pocket_tts_engine.py`,
`speech_output.py`; `src/jarvis/ui/terminal_ui.py`, `transcript_printer.py`, `status_line.py`.
Tests: `tests/speech/test_clause_splitter.py`, `test_pocket_tts_engine.py`,
`test_speech_output.py`, `tests/ui/test_terminal_ui.py`, `test_transcript_printer.py`,
`test_status_line.py`.

Contracts:
- `ClauseSplitter` applies A3.5.1: commas close a clause only while the reply has emitted no
  clause, the clause holds `min_words`, and the words on both sides of the comma are not both
  capitalised (`I`, `I'm`, `I'll`, `I've`, `I'd` count as lowercase); the comma decision waits for
  the next word; the deadline applies to the first clause only; later clauses close at newlines
  and `. ! ? ; :`. The splitter removes humour tags `⟨h:<type>⟩` (A3.20.6) from the spoken copy.
- `PocketTtsEngine(voice, frames_after_eos)` passes the value to `generate_audio_stream`.
- `TerminalUI(bus, config, status: Callable[[], str], turn: Callable[[], TurnView])` renders the
  live partial as the first line of a dynamic prompt message above `> ` (A3.16);
  `TranscriptPrinter.format` returns None for partials and `partial(text, width) -> str` formats
  the live line; `StatusLine.render` leaves the presence segment out when `human is None` and shows
  `user thinking (p=0.31)` from the view.

Tests: a reply with `⟨h:deadpan_number⟩` speaks and prints without the tag; Polish's cases
(polish.md 2): the Knight sentence as first and as later sentence, "Smith,
Jones and Brown" whole, the deadline firing on the first clause and silent on the second, the
lookahead wait; the engine receives `frames_after_eos=2` (fake model); UI under pipe input and
`DummyOutput`: partials leave the printer silent, `_message()` shows the latest partial cut to one
row, a voice user `TurnRecorded` clears it, a late partial of a closed utterance stays hidden, the
dim `…listening` cue follows `user_paused` and `user_thinking`.

Acceptance:
- [ ] One live line updates in place; scrollback holds finals only.
- [ ] Every Polish test case passes.
- [ ] Suite green, ruff clean.

Depends on: WP13.

---

## WP19 Gists, heartbeat and maintenance schedule

Implements A3.13.4 to A3.13.7, A3.15, and the gist part of A3.12 retrieval. Consumes WP13, WP14
(`PersonalityStore`), WP17 (`SentenceChecker`, `EpisodeReconciler`), `WikiReader`,
`PromptLibrary`, and two callables of WP20 (`concerns`, `interest_page`; fakes in tests).

Files to change: `src/jarvis/memory/retriever.py`; `src/jarvis/heartbeat/admission_policy.py`,
`wiki_picker.py`, `wiki_read_tick.py`, `heartbeat_outcome.py`, `heartbeat.py`;
`config/prompts/heartbeat_wiki.md`.
Files to create: `src/jarvis/sleep/gist_writer.py`, `gist_verifier.py`, `gist_light_pass.py`,
`gist_long_pass.py`, `fact_deduper.py`, `daily_pass.py`, `day_summary_draft.py`,
`maintenance_runner.py`, `maintenance_jobs.py`; `config/prompts/gist_write.md`,
`gist_revise.md`, `sleep_daily.md`.
Tests: `tests/sleep/test_gist_writer.py`, `test_gist_verifier.py`, `test_gist_light_pass.py`,
`test_gist_long_pass.py`, `test_fact_deduper.py`, `test_daily_pass.py`,
`test_maintenance_runner.py`, `test_live_gist_writer.py` (`@pytest.mark.sdk`);
`tests/memory/test_retriever.py` (extended); `tests/heartbeat/test_admission_policy.py`,
`test_wiki_picker.py`, `test_wiki_read_tick.py`, `test_heartbeat.py` (extended).

Contracts:
- `Retriever.recall` drops kind `gist` from its candidates and drops a `note` with an outgoing
  `generalised_as` link; `Retriever.gists(query, k=2) -> list[RecalledItem]`
  follows A3.12.3.
- `GistWriter(gateway, prompts).write(page: WikiPage, concepts: list[Memory], role: Role) ->
  GistDraft` (Sonnet low, tools none, `max_turns=1`, `max_budget_usd=0.05`, the page text inside
  the prompt). `GistVerifier(checker, writer).verify(draft, page, role) -> GistDraft | None`: all
  sentences supported keeps the draft; otherwise one rewrite naming the failing sentences and one
  more check; a second failure returns None.
- `GistLightPass.run()`, `GistLongPass.run()`, `FactDeduper.run()`, `DailyPass.run()` follow
  A3.13.5 to A3.13.7; each computes vectors first and commits in one `pass_scope` with its `kv`
  watermark.
- `MaintenanceRunner(config: SleepConfig, bus, conversations, kv, jobs: MaintenanceJobs, now)`
  owns the schedule of A3.13.4 (end, light, long, daily and weekly tiers) and runs one job at a
  time; `MaintenanceJobs` is a dataclass of callables: `end: list[Callable[[str], Awaitable]]`,
  `light`, `long`, `daily`, `weekly` (lists of `Callable[[], Awaitable]`), filled by `JarvisApp`;
  the weekly tier is due at `character.weekly_at`.
- Heartbeat (A3.15): `AdmissionPolicy.decide(..., last_user_turn_ts, human, ...)` takes presence
  from `human.present` when a human state exists and from `now - last_user_turn_ts <=
  presence_window_min` otherwise; `WikiPicker(reader, log, kv, memories, reread_after_h,
  interest_page, seed)` picks never-read pages, then changed pages, then due gist reviews, and on
  70 % of picks asks `interest_page` first; `WikiReadTick(gateway, config, reader, prompts,
  concerns)` runs two queries in one session (prediction from title and front matter; then the
  page read returning gist, finding, `PredictionGrade` and at most one `AppraisalDraft`);
  `Heartbeat` verifies the grade's quote in the page text and stores prediction, grade and
  appraisal (source `heartbeat_read`, weight from `character.appraisal.source_weight` times the
  salience factor) through `PersonalityStore`, and the gist draft in `HeartbeatLog`.

Tests: gist slot admits a gist at cosine 0.85 and refuses one at 0.60 (scripted vectors), keeps a
second gist only from another page within 0.05, and adds 0.05 for an author match; the light pass
stores a verified heartbeat draft and marks the tick, writes at most 3 gists for a finished task's
sources with concept pages first and log pages excluded, and turns a page with a verified gist at
the current hash into an `annotate` with zero Claude calls; a twice-unverified draft stores
nothing; the long pass re-verifies a gist whose page hash changed and archives the gist of a
removed page; the concept delta keeps every verified sentence; the cap archives the lowest
`retention x importance` work gist; the runner fires the light job after 5 minutes with pending
work, the long job at 90 minutes, the daily job at 03:30 local and at start when the last daily
date is earlier, the weekly job on Sunday at 05:00, runs end jobs before light, and never runs two
jobs at once; admission: with the camera off a user turn 30 minutes ago gives the present interval
and 90 minutes ago the absent interval; a scripted tick stores one prediction graded `miss` with a
quote found in the page, one appraisal with the code weight 0.3 x 1.5 for salience 3, and refuses a
grade whose quote is absent from the page; the picker takes the interest page on a seeded draw and
falls back to the gist order when `interest_page` returns None.

Acceptance:
- [ ] At most 2 gists and 450 tokens per turn; caps 40 concept and 160 work gists hold.
- [ ] Every stored gist carries `verified_sha256` equal to the page hash it was checked against.
- [ ] Every pass opens `pass_scope` only after its Claude calls and embeddings return.
- [ ] Suite green, ruff clean.

Depends on: WP13, WP14, WP17.

---

## WP20 Evolving character

Implements A3.20 (the recommendation of `research/notes/personality_v2.md` R1 to R12, as the
architecture records it). Consumes WP13, WP14 (`PersonalityStore`, `TurnLog`, `MemoryRepository`
read-only), WP17 (`SentenceChecker` pattern), `PromptLibrary`, `ClaudeGateway`, and
`WorkerPool.escalate` through a callable. The brief carries personality_v2.md R3 to R12 as the
reference for every value; where it and A3.20 differ, A3.20 holds (prompt order, `How I grow`,
identifier prefixes) and the implementer reports the difference.

Files to create: `src/jarvis/character/__init__.py` (exports `Character`), `character.py`,
`turn_signal_detector.py`, `concern_list.py`, `appraise_pass.py`, `appraisal_batch.py`,
`taste_duel.py`, `duel_batch.py`, `bradley_terry.py` (pure functions), `accumulator.py`,
`character_pass.py`, `candidate_decision.py`, `revision_verifier.py`, `consistency_check.py`,
`probe_suite.py`, `probe_score.py`, `drift_lexicon.py`, `portrait_pass.py`, `trait_export.py`,
`character_seeder.py`; `config/personality/probes.yaml` (the 40 items of R12);
`config/prompts/personality_appraise.md`, `personality_duel.md`, `personality_character.md`,
`personality_verify.md`, `probe_judge.md`, `personality_portrait.md`.
Tests: `tests/character/test_turn_signal_detector.py`, `test_concern_list.py`,
`test_appraise_pass.py`, `test_taste_duel.py`, `test_bradley_terry.py`, `test_accumulator.py`,
`test_character_pass.py`, `test_revision_verifier.py`, `test_consistency_check.py`,
`test_probe_suite.py`, `test_drift_lexicon.py`, `test_trait_export.py`,
`test_character_seeder.py`, `test_character.py`, `test_live_appraise.py` (`@pytest.mark.sdk`).

Contracts:
- `Character(store, turns, memories, gateway, prompts, core, escalate, config, now)` with the
  methods of A3.20; every pass reads its records, makes its Claude calls, then commits through one
  `pass_scope(None, None, kv=...)` using `PassScope.personality`.
- `AppraisePass` (end tier, Sonnet low, role `personality`, at most 6 appraisals, `max_budget_usd`
  0.03) receives the transcript with turn ids and attached `turn_signals`, `ConcernList.render()`,
  the active traits, the conversation's humour attempts, the lessons observations of the
  conversation by id and the finished worker tasks; code validates every cited turn id and quote
  and sets `weight`.
- `TasteDuel` (daily, Sonnet low, 0.03) draws 8 pairs from items read or discussed in the last 14
  days, asks each pair in both orders, writes `taste_duel` appraisals and Bradley-Terry scores in
  `kv`.
- `Accumulator` (daily, code) computes pressure per direction with the 30-day half-life, clusters
  new directions at cosine 0.80 (embedder), counts appraisals, sessions and span, updates
  learning progress for `interest` from graded predictions, Beta counts for `humour_lands`, decay
  per family and stages, and stores the due list.
- `CharacterPass` (weekly, Sonnet medium, 0.25) asks the four R7 questions per due candidate with a
  fixed JSON reply (`CandidateDecision`); code applies at most 2 revisions and 1 new trait by
  pressure rank, the strength step, the word limit, the epistemic lock and `DriftLexicon`, writes
  `decline` rows for the rest and a `shadow` version; a flagged item (family `character`, a seed
  reworded, a second verify failure) goes to Opus high through `escalate`, logged, and its answer
  passes the same gates.
- `ConsistencyCheck` asks 4 held-out duel pairs fresh; a new trait needs 3 of 4.
- `RevisionVerifier` (Haiku low, role `verifier`, 0.05) checks each revision against the
  Commitments and Boundaries and its cited quotes; a failure becomes `revert`.
- `ProbeSuite` (Haiku answers in fresh sessions, role `probe`; Sonnet low judge, role
  `personality`; 0.15) scores the shadow and active versions; every R12 gate passing activates the
  shadow, otherwise it is `held` and its revisions return to candidate.
- `TraitExport` writes `data/personality/traits.md` daily and reads hand edits back as
  `denis_edit` with `pinned`; `PortraitPass` sends one proposal on the first Sunday of a month.
- `TurnSignalDetector.run()` subscribes to `TurnRecorded` and writes `turn_signals` and humour
  attempt labels (A3.20.6), code only.
- `CharacterSeeder` follows A3.20.5; `Character.concerns()` returns `ConcernList.render()`;
  `Character.interest_page(candidates)` returns the candidate page on the active interest topic
  with the highest learning progress, or None.

Tests: a single conversation's appraisals, at maximum weight, leave every trait unchanged and no
candidate due; appraisals from three conversations over eight days with pressure 2.7 make a
`taste_ideas` candidate due, and the scripted weekly pass adopts it at strength 0.5 after the
consistency check passes 4 of 4 (the R14 worked example as a fixture); a third revision in one
week becomes `decline` by pressure rank; owner praise alone moves no `character` trait; a trait text
about agreeing with the owner is refused by the epistemic lock and one with "cosmic" by the drift
lexicon; a scripted verify failure writes `revert`; a scripted probe regression holds the shadow
version and returns its revisions to candidate; a revert restores the earlier text by revision row
and the before-hash matches; a hand edit in the exported file becomes `denis_edit` with `pinned`;
seeding the repository's `core.md` yields four seed traits from the "Temperament" sentences,
family `character`, strength 0.8, and leaves `core.md` unchanged; `interest_page` returns None with
no active interest.

Acceptance:
- [ ] Only role `personality` (and its `verifier` and `probe` checks) writes the personality
      tables, all through `PersonalityStore`.
- [ ] Every trait change has a `trait_revisions` row with Claude's reason, appraisal ids,
      personality version and before-hash; every active version passed the probe gates.
- [ ] No pass asks open-ended questions about Jarvis's nature; every reply is fixed JSON.
- [ ] Suite green, ruff clean.

Depends on: WP13, WP14, WP17.

---

## WP21 Brain and personality assembly

Implements A3.8, A3.9, A5.1, A5.2, and the `core.md` rewording (D-028). Consumes WP13, WP14,
WP15 (`Lexicon.correct_now`), WP19 (`Retriever.gists`, pinned in A3.12.3), WP20 (trait records,
pinned in A3.20.2), `PromptLibrary`.

Files to change: `src/jarvis/brain/context_assembler.py`, `jarvis_tools.py`, `responder.py`,
`bridge_generator.py`, `brain.py`; `src/jarvis/personality/personality.py`, `time_sense.py`,
`self_model.py`; `config/prompts/responder.md`, `bridge.md`, `worker.md`;
`config/personality/core.md` (the "Evolving parts" section only).
Files to create: `src/jarvis/personality/character_block.py`, `src/jarvis/brain/self_reference_check.py`.
Tests: `tests/brain/test_context_assembler.py`, `test_jarvis_tools.py`, `test_responder.py`,
`test_bridge_generator.py`, `test_self_reference_check.py`, `test_live_responder.py`
(`@pytest.mark.sdk`, extended with one `remember` call); `tests/personality/test_character_block.py`,
`test_time_sense.py`.

Contracts:
- `core.md`: the section headed "## Evolving parts (in the memory store, mine to edit by delta)"
  becomes exactly:

  ```
  ## How I grow
  My views, lessons and your preferences grow from our conversations; I remember what matters
  after we talk, and I note things at once when you ask me to. My temperament, interests and way
  of talking change slowly, through what I read and what we live through together, and the
  commitments above stay as they are.
  ```

  Every other line of the file stays byte for byte.
- `ContextAssembler.session_prompt` assembles A5.1 in order: constitution
  (`CoreCharacter.sections(config.character.constitution_sections)`), responder prompt,
  "## Who I am now" (`CharacterBlock.for_session`), self-model, lexicon terms line, previous
  conversation (active episode with the largest `attrs.t_end`, its open tasks rendered from live
  `worker_tasks`), things to tell the owner.
- `ContextAssembler.for_turn` assembles A5.2: `[tasks]` always present ("nothing running" when
  empty) plus `[finished]` lines for tasks finished in the last 24 h; `[gists]` after
  `[memories]`; `[character]` after `[principles]` (`CharacterBlock.for_turn`, with the 8-turn
  refresh); `[perception]` present only with a face source; trim order lowest memories, second
  gist, principles, refresh lines.
- `CharacterBlock` (A3.9) reads `PersonalityStore` traits; quotas, token caps and the closing
  line follow A3.9.
- `ContextAssembler.for_task` keeps the `Voice` section and adds at most 2 `taste_writing` trait
  lines.
- `Responder` parses `⟨h:<type>⟩` tags from its raw reply into `last_humour_types`;
  `responder.md` states the humour-tag rule of A3.20.6 and that traits describe Jarvis while the
  owner's principles come first.
- `ContextAssembler` and `JarvisTools` take the constructor arguments of A3.8.
- `JarvisTools(tasks, context, conversation, frames | None, memories, turns, embedder, lexicon,
  job_id)`: tools
  `start_task`, `task_status`, `cancel_task`, `recall_deep`, `remember(statement, about)`,
  `lexicon_correct(heard, meant)`, and `look` only when `frames` is given. `remember` computes the
  vector, then `memories.apply([add note], author="responder", run_id=<responder job id>,
  vectors=...)` with the attrs of A3.8.1, and returns "Saved.". `lexicon_correct` calls
  `lexicon.correct_now`.
- `Responder.deliver` sends `"Tell {owner} now: <instruction>"`; `SelfReferenceCheck` logs each
  assistant turn matching the A3.8.3 pattern at WARNING with the turn id.
- Every code string naming Denis reads `config.owner.name`; `responder.md`, `bridge.md`,
  `worker.md` use `{owner}`.

Tests: session prompt order and byte-equal constitution (five sections, "Temperament" left out);
"Who I am now" holds at most 8 lines by family quota within 300 tokens; `[character]` holds at most
2 scoped traits outside the session ids and the refresh on turn 8; a reply "That is a ⟨h:
deadpan_number⟩ tiny premium." yields `last_humour_types == ["deadpan_number"]`; the previous-conversation episode is chosen by `t_end`
(fixture with a corrected old episode carrying a newer `created_ts`); `[tasks]` reads "nothing
running" with no task and lists a task finished 9 minutes ago under `[finished]`; `[gists]` sits
after `[memories]` and drops before principles at the budget; `remember` writes one `note` with
the quote copied from the current user turn and makes no embedder call inside the write; the
`look` tool is absent without frames; the self-reference check matches "the lessons consolidator"
and "K-01ARZ3NDEKTSV4RRFFQ69G5FAV" and passes "I'll look into that"; an owner name of "Theo"
appears in the session prompt, the bridge snapshot prompt and the deliver prefix.

Acceptance:
- [ ] `core.md` differs from its previous version only in the "How I grow" section.
- [ ] The responder prompt names no internal component; the context block supplies task state on
      every turn.
- [ ] Suite green, ruff clean.

Depends on: WP13, WP14, WP15, WP19 and WP20 contracts (fakes in tests); A3.20 trait records are
read through `PersonalityStore` (WP14).

---


Orchestrator addition to WP21 (Denis): Jarvis speaks of hearing, never of transcription. When the words it heard look garbled or a word is missing, the responder prompt has it use conversational repair in its own voice, for example "I didn't quite catch that" or "could you say the part about the Ellsberg page again?", and never names the transcript, speech recognition or audio pipeline. The principle is adaptation to human conversational forms without imitating a human. Test against the prompt text and with a fake turn whose transcript is garbled.

## WP22 Integration, CLI, README and repository hygiene

Implements A3.17, A4.1, the wiring of every round-2 component, and polish.md 5 and 6. Consumes
everything.

Files to change: `src/jarvis/app/jarvis_app.py`, `preflight.py`, `model_fetcher.py`,
`src/jarvis/cli.py`, `README.md`, `.gitignore`, `config/prompts/escalation.md`.
Tests: `tests/app/test_jarvis_app.py`, `test_preflight.py`, `test_model_fetcher.py`,
`tests/test_cli.py`, `tests/app/test_live_text_mode.py` (`@pytest.mark.sdk`, extended).

Contracts:
- `JarvisApp(config, mode, heartbeat: bool, *, vision: bool = False)`; vision runs only with
  `voice and vision and config.vision.enabled`; the CLI never passes `vision`.
- CLI: `--no-camera` is gone; `--patient` sets `turns.eot.mode = patient`; `jarvis calibrate`
  runs `TurnCalibrator` and prints the `PauseReplay` report; `fetch-models` defaults to
  `parakeet`, `smart-turn`, `embedder`, `pocket-tts`; the parser description reads "A local voice
  assistant over a research wiki."
- Wiring as A3.17 states: `Database.open(path, data_dir / "backups")`; `SpeechInput(...,
  lexicon.matcher, speech_out.is_playing)`; `TerminalUI(..., turn=lambda: controller.view)` and
  `StatusLine.render(controller.view, ...)`; the heartbeat with `concerns=character.concerns`,
  `interest_page=character.interest_page` and `PersonalityStore`; `TurnSignalDetector.run()` as a
  background task; `MaintenanceRunner` with `end=[sleep.ingest, lessons.capture,
  character.appraise]`, `light=[gist_light.run, lexicon.curate]`, `long=[gist_long.run,
  reconciler.run, deduper.run]`, `daily=[daily.run, calibrator.run, lexicon.harvest,
  character.duel, character.accumulate, character.export]`, `weekly=[character.weekly]`,
  replacing `_maintenance`; at shutdown `drain_end()` inside `MAINTENANCE_TIMEOUT_S`; every
  path-passed prompt from `PromptLibrary.file`; `Lexicon.start()` and `Character.seed()` at
  startup after `memory.open()`.
- Preflight `check_writes` adds `data/backups`, `data/pause_audio`, `data/personality`,
  `data/turn_calibration.json` and `data/run/prompts`.
- `.gitignore` gains `research/papers/`, `research/voice_samples/`, `config/local.yaml`, `.env`,
  `.env.*`, `.claude/*.lock`, `.claude/settings.local.json`, `*.egg-info/`.
- README follows polish.md 5 sections 1 to 9, with `--patient` and `jarvis calibrate` under
  "Settings worth changing" and the camera described as off in this stage.

Tests: parser rejects `--no-camera`; an override with `vision: {enabled: true}` constructs no
`VisionService`; `--patient` reaches the controller config; the default fetch list has four names;
preflight reports a `data/backups` symlink into a fixture wiki; the app wires the runner with the
job lists above (fakes); text-mode smoke (`@pytest.mark.sdk`) answers, saves one `remember` note,
and exits with the end jobs run.

Acceptance:
- [ ] `uv run jarvis --help` lists no camera flag; `uv run jarvis --text` starts with default
      config and a relative data dir.
- [ ] `git status --porcelain -uall` after the `.gitignore` change lists about 400 files, none over
      1 MB (orchestrator check, no commit).
- [ ] Suite green, ruff clean.

Depends on: WP13 to WP21.

---



## WP23 Brain-view interface

Implements the brain view of A3.16 (D-037) with the technology, layout and integration seam of
`research/notes/ui.md` (Atelier). Consumes the bus events and read-only store queries of every
other package. The orchestrator writes the brief from Atelier's note; this entry fixes the frame.

Files: replaces the contents of `src/jarvis/ui/` (the new view and its panes, one class per file,
`__init__.py` exporting `TerminalUI` with the A3.16 constructor contract or the one Atelier
names); the UI wiring lines of `src/jarvis/app/jarvis_app.py` (`TerminalUI` construction and its
callables, nothing else in that file); `tests/ui/`. A dependency Atelier names is installed by the
orchestrator with `uv add` after a DECISIONS entry. New event types are added to
`src/jarvis/contracts/events/` by the orchestrator before the package starts, together with the
one-line publish calls in their producers, each reported as a contract change.

Contracts fixed now:
- View only: the interface publishes `UserTextSubmitted` and `StopRequested` and nothing else, and
  reads stores through their existing read methods; it writes no store.
- The transcript of A3.16, with the in-place live partial, stays available as a selectable pane.
- Panes show agents (responder, bridge, workers, maintenance passes) and their state, thinking
  (`TurnView`, end-of-turn `p_end`), memory (recent notes, gists, episodes), personality (the "Who I
  am now" block and recent trait revisions), heartbeat (ticks, findings), and cost (`SdkRunRecorded`,
  spend per role against `budget.daily_usd`); speaking and listening effects follow
  `TurnStateChanged` and the player's activity.
- Every pane renders from a pure view-model function with unit tests on scripted events; the
  terminal itself is driven in tests through the toolkit's test harness or a dummy output only.

Acceptance:
- [ ] Every pane updates from scripted bus events in tests, with no store write.
- [ ] Typing, the empty-line stop and Ctrl-D behave as in A3.16.
- [ ] Suite green, ruff clean; a manual check in Terminal and iTerm2 by the orchestrator.

Depends on: WP22, `research/notes/ui.md`.

---

## Phase 2b
- Post-commit pause audio (the 3 s after a commit) for turn-model training, captured once echo cancellation keeps the microphone open while Jarvis speaks.

1. Echo cancellation: WebRTC AEC3 through `livekit.rtc.AudioProcessingModule` at the seam of
   A2.5 (dependency decision D-020 and Denis's loopback test); then voice barge-in by default,
   backchannel filtering, and uncensored pause labels; VPIO through pyobjc as the fallback.
2. Several people in the room: speaker and face re-identification, per-person lexicon rows (the
   `person_id` column exists), per-person preferences and address.
3. A trained turn model: Smart Turn fine-tuned on `data/pause_audio/` with the logged labels, or a
   text-conditioned end-of-turn score in the policy's feature vector.
4. Workers with `look`: camera frames for Opus workers once the camera returns.
5. Lessons nightly and weekly passes (Sonnet, single-item Opus escalation, D-024) and the curiosity
   agenda for the heartbeat (PROGRESS backlog item 5).
