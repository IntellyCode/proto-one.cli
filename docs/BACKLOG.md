# Backlog

Paths under `research/`, `plans/` and `.claude/`, commit ids and the tag
`full-jarvis-2026-11-26` cited in this file name the private development record.

Ideas Denis has raised or accepted that wait outside the current round. Each one waits for
evidence or a decision before it enters a plan. When a round adopts an item, the item moves to
that round's plan and its line under Adopted records the round.

## Open

### Bugs

B2. **The Qwen crackle's root cause.** The cause is read from the live per-clause gap and
    underflow logs (D-314). Denis (2026-11-14).
B3. **A patient-mode test that waits on real time.**
    `test_patient_mode_commits_at_patient_commit_ms_and_stores_the_audio` waits on real time and
    fails at times under full-suite load.
B10. **The large Qwen voice.** The 1.7B model loads at 3.18 GB of MLX memory with a 4.72 GB peak
    and runs at real-time factor 1.11 on this Mac (HANDS live check, 2026-11-15); `tts.qwen_size:
    small` stays the setting while live speech needs real time and the 6 GB local ceiling holds.

### Vision and presence

V1. **The camera as a tool.** Models call one tool to see the world through the camera, beside
    face identification; a capture can travel attached to the owner's turn. Open questions from
    Denis: whether the last couple of seconds travel with a turn, and whether a Jev model controls
    it. The screen is the `mac` component's screen set (D-320, D-323). Denis (2026-11-14).
V4. **Jev-style fast decision models.** A one-forward-pass typed decision model (openJev, jevoS and
    their kind) behind the System 1 port, for faster replies and for decisions such as end of
    turn, interjection, routing, effort, address, and where to click on a gridded screenshot,
    measured for accuracy and speed against Haiku. Meetings (Zoom, Google Meet, Teams) are rebuilt
    on such clicking once it holds. Notes: research/notes/system1_models.md,
    research/notes/mind_voice.md. Denis (2026-11-14).
V5. **One Jarvis across devices.** Denis's question: Jarvis runs on a Mac mini at home and still
    works with what he does on his laptop; its code and memory move between devices, a distilled
    version travels with him, and both cases hold when he is home and working on his computer.
V6. **Brain view phase 2.** Live detail from new events (worker steps, recalls, clauses, speech
    level, passes, appraisals, trait revisions) on round 3's pages (research/notes/ui.md); an
    experimental branch.

### Agency and channels

C1. **Meetings.** Jarvis sits in a call like in a room and speaks when addressed; Zoom first.
    `exp/meetings` holds the parked first build; Chrome is a likely route. Denis (2026-11-14).
C2. **Email to Jarvis.** A dedicated Jarvis account that accepts mail only from Denis by
    forwarding; secret leakage is the open risk. Denis creates the account himself.
C3. **WhatsApp.** Jarvis reads and answers WhatsApp for the owner.
C4. **Initiative and joining talk.** Jarvis takes part when the room talks among itself, and once
    the camera returns notices what is going on and acts on its own in the day. Denis: the main
    risk is bombarding him with questions, so any design starts from strict restraint and rate
    limits. Acting on Denis's behalf comes later.
C5. **A DeepSeek tool (plugin, off by default).** DeepSeek is a tool Jarvis can hand long execution
    work to, the way the owner uses it. `config/jarvis.yaml` ships it disabled; every DeepSeek
    setting (enable flag, base URL, model names per slot, API key) lives in `config/local.yaml`.
    The tool starts a Claude Code CLI session pointed at DeepSeek's Anthropic-compatible API
    through per-session environment variables, after a short probe of which CLI features behave
    the same. Denis (2026-11-13).
C6. **A guest's words after a read-back.** A guest's words first after a mail, WhatsApp or Safari
    read-back leave the staged send waiting until System 1 drops it or its code's `CODE_TTL_S`
    (600 s) ends it.
C7. **The gate's kept turns off the record.** Off the record the gate reads kept turns alone, so a
    read-back's action expires.
C8. **Full Disk Access for Mail search.** Full Disk Access makes Mail search faster; the owner's
    choice. Denis (2026-11-15).
C9. **Direct routing to a living companion.** Denis's words reach the companion they concern in
    parallel with System 1, which saves System 1's time to the tool call (about 1-2 s, round 9
    plan section 6.7). The open cost is a second actor on the same words: System 1 also messages
    the companion, so the companion acts twice; a classifier that decides the target is the work,
    and decision 7 makes routing understanding. The warm companion and the short replies carry
    the larger share of the gain. Denis (2026-11-15).

### Self-learning and memory

L2. **Memory that holds for years (study first).** A memory system robust to the facts Denis
    states and adaptable over years: some memories stay always in the conversation, tiers follow
    the forgetting curve and use, rules hold regardless of use. The study maps the memory as built
    (FSRS stability, tiers by retrievability and pins, D-132 to D-134), reads the research
    (MemoryBank, Generative Agents, Letta core memory, A-MEM, LightMem, ACT-R, long-horizon
    evaluation, corrections overriding old facts, contradictions, drift, growth and cost) and
    ends in a plan discussed with Denis. It covers standing promises, the similarity floor for
    every memory kind, research/notes/memory_v2.md, a tension ledger of contradictions and changes
    of mind, how a preference about how Jarvis speaks reaches the voice at once, and skill files
    beside memory for learned procedures.
L8. **Progress keeper (Denis, 2026-12-02).** An agent of the self-improvement loop that does no
    work, research or reading of its own: it holds the history of decisions, with when and why
    each was made, keeps docs/DECISIONS.md loaded up to a standing depth, and places the relevant
    history beside every finding the other agents produce. Code puts that history in front of each
    step of the loop, so a finding is always read against the decision behind it.
L3. **Curiosity agenda.** The heartbeat keeps open questions from its findings and conversations,
    pursues the most promising one each tick, writes a note, and opens new questions; a daily
    journal holds its reflections.
L4. **Gists of an earlier root.** A gist keyed on the path of a page under an earlier root takes
    the home-relative path of the same page, so the gist meets its page again.
L7. **A learned type keeps its front matter.** `revise` writes a learned type's front matter
    through `yaml.safe_dump`, keeping every key and dropping the owner's YAML comments.

### Conversation and hearing

H2. **Language-independent fillers and backchannels.** A learned or Claude-judged signal takes the
    place of the `words.filler` and `words.acknowledgment` lists, so every language works alike.
H3. **Two-stage keyword spotter for the muted path.** An always-on openWakeWord-class spotter with
    one Parakeet confirmation pass. Decided by recall on Denis's voice.
H4. **Haiku transcript fix-up.** A Haiku pass over transcripts, built when the lexicon matcher
    leaves visible errors after use.
H5. **OpenAI's voice models as ears or mouth.** Realtime and speech-only models against Parakeet
    and the local TTS: expressiveness, latency, word timestamps, cost, privacy, offline use. A
    model that answers needs Denis's decision on the model policy.
H6. **True rewind of a discarded first line.** Used if the `[Unspoken]` signal leaves the voice
    repeating itself: the SDK branches a session at a chosen message (`resume`,
    `resume_session_at`, `fork_session`), measured 0.7 s reconnect and 1.7-1.9 s to the first token.
H10. **Barge-in with echo cancellation on.** With `echo_cancel` and `voice_barge_in` both on, any
    speech interrupts, so `HalfDuplex.barged_in` reads `echo_cancel` too.
H14. **Playback headroom.** Three 20 ms buffers of headroom are checked for crackle in a long
    answer while a worker runs.
H19. **System 1 thinks between tool steps (between_tools).** The API accepts
    `thinking: {"type": "between_tools"}` for Sonnet 5.5 (effort `high` or below). CLI 2.1.337
    (SDK 0.2.190) accepts only `enabled`, `adaptive` and `disabled` for `--thinking`. The env
    `CLAUDE_CODE_EXTRA_BODY` `{"thinking":{"type":"between_tools"},"context_management":{"edits":[]}}`
    reaches the API and goes into every CLI request; WebFetch's and WebSearch's side requests to
    the small model return 400 `thinking.type.between_tools is not supported for this model`
    unless `ANTHROPIC_DEFAULT_HAIKU_MODEL` and `ANTHROPIC_SMALL_FAST_MODEL` point at the session
    model. Measured on Denis's replayed turns through the full Jarvis, 5 instances each
    (2026-12-05): first text 0.82 s median (p90 1.13 s) against 1.93 s (p90 2.83 s) under
    adaptive; first sentence 1.04 s against 2.10 s; zero turns with thinking before speech against
    42 of 49 under adaptive. Trigger: a CLI release whose `--thinking` accepts `between_tools`;
    then the responder alone gets it. Denis (2026-12-05).

H20. **Acknowledgements and backchannels from a classifier (Denis, 2026-12-05).** While Denis
    speaks, and at the start of a turn that needs reasoning, a classifier draws what to say from
    a probability distribution over short phrases: a hum, "yes", "on it", and the empty phrase,
    with some randomness, as a friend nods while listening. The phrase sounds within a second;
    System 1 receives it with the turn and continues from it, and its brief then leaves the
    acknowledgement to the classifier. Measured 2026-12-05: System 1's first token comes 0.67 to
    0.81 s after the query on short turns, first audio 0.87 to 1.79 s, so the gain lies in
    turns where System 1 thinks or calls tools first, and in backchannels during his speech.
    Open: what the classifier is (the model policy keeps local models to hearing and speech, so a
    learned head like `AddressClassifier` fits the policy, a local LLM needs Denis's word),
    and how the model tunes its distribution. Belongs to the self-improvement stage.

### Maintenance

M1. **Retire the migration-only code** once every existing install reports the
    current schema: the version-1 to -5 steps of `memory/migrator.py` with `legacy_owner` and the
    `config_dir` parameters of `Migrator`, `Database.open` and `MemoryStore.open`;
    `lexicon/lexicon.py` `_share_terms`; the earlier-calibration tolerances in
    `turns/pause_sample.py`, `turns/end_of_turn_policy.py` and `turns/turn_calibration.py`; the
    `bridge_source` and `bridge_text` columns, fields and writers; `tests/memory/round_*_schema.sql`.
    The snapshot-before-migration machinery stays.
M5. **Parked.** Ghost shelf of missing cited works; the bridge to a second wiki author (wiki
    change watch, questions for them); spoken debate and critique formats; the answer ladder with a learned
    depth dial; spaced resurfacing.
M8. **Schema-constrained ingest output.** `ClaudeAgentOptions.output_format` (SDK 0.2.179,
    passed to the CLI as `--json-schema`) constrains a session's replies to a JSON schema and
    returns them in `ResultMessage.structured_output`. The option is per session, and the ingest
    session asks two queries with different schemas (`IngestExtraction`, `MemoryOpsBatch`). A
    marked sdk test runs the ingest prompt of a stored conversation once with the
    `IngestExtraction` schema and records duration, cost and validity in `research/notes/`; when
    it holds, the ops query opens its own session with its schema. Study:
    `research/notes/r10_ingest_study.md`.
M6. **Show and panel tests that pin tool order and read private fields.** The show and panel tests
    that pin tool order and read `_process`, `_command` and `_client` move to behaviour assertions.
M7. **The reply-only tests.** These tests assert a reply line as their only check and stay:
    `tests/show/test_show.py::test_reopen_shows_the_panel_again_and_an_unknown_task_lists_the_panels`,
    `tests/show/test_artifact_tools.py::test_save_with_no_panel_and_no_files_answers_the_empty_line`,
    and `tests/show/test_show_tools.py::test_show_of_a_relative_path_asks_for_an_absolute_one`.

### Parked in rounds 12-16 (moved from project memory, 2026-12-18)

P1. **Task boundaries by topic change.** A new subject ends the previous task, which is submitted
    for good and may think and act in parallel; addenda reach a running task ("and for the
    other one..."). Denis, 2026-12-16.
P2. **A smarter end of turn** than the fixed commit floor, possibly the reflex's silence classes.
P3. **Reflex tools.** For a quick lookup (time, date, today's calendar) the reflex calls the fast
    tool and injects call and result as it injects the opener; Sonnet only phrases the answer. Time
    and date from a template in Jarvis's style (12-hour, "It's seven o'clock, sir."). Denis, 12-16.
P4. **Reflex learning.** The self-improvement loop adapts phrases and retrains the heads from logs
    and corrections; fine-tune EmbeddingGemma on a desktop GPU and export to MLX once months of
    logged turns give real labels; phrase selection by language (English only today).
P5. **Sleep mode** (thread `sleep-mode`): always on, suspended until he speaks; the transcription
    key works in sleep. Measure a sleeping Jarvis's memory first. A candidate first feature for
    Jarvis's own planning stage.
P6. **From threads:** speech speed per context; Jarvis's identity test suite; the conversation-style
    hand-back ("what's on your mind?").
P7. **Mac tools, agreed 2026-11-26:** Messages (sends in two steps), Contacts, Notes and Shortcuts
    (study JonathanRReed/Apple-MCPs, MIT; write our own); the tool package as its own repository,
    in-process plus stdio, PyPI only after live tests and Denis's confirmation; merge frequent tool
    chains once logs show them.
P8. **Bugs seen live, 2026-11-26:** the Input Monitoring key tap registers nothing; the waiting
    transcription collection is not inserted before a new piece (D-490 a); self-interruption at the
    first reply after start (canceller not yet adapted); the "Speech onset opens a session fork" log
    line fires when a fork already exists.

## Adopted

- Round 2: text-first end-of-turn, dictionary, task-status fix, remember tool, consolidation
  schedule, responder framing, clause splitter, voice choice, single-line partials, wiki gists,
  evolving personality, brain-view interface (soc_die), README for a second user, commands that
  run without the wiki.
- Round 3 (commit 8580c10): the first line at the first pause, end of turn without word cues,
  tolerant config loading, several people in the room, addressed or mentioned, memory tiers for
  the mind, auto-mode workers, narration tempo, the UI redesign with honest state, expressive
  delivery.
- Round 6 (commit fbcd6af): task results go to System 1 (D-085).
- Round 7: typed turns in the memory pass (D-101); per-turn recall and the privacy gate (D-102);
  the log at INFO with words at DEBUG (D-103); the large pass classes split (D-107); typed turns
  answered in text (D-098); committed turns carry their words (D-097); speaker bands and
  corrections (D-130, D-131); the lessons passes (D-135); file reading by System 1 (D-115);
  workers in any folder (D-111, D-114); worker check-ups (D-119); places (D-123, D-124);
  intentions (D-125); the `reload` tool (D-127); second-thought cut-ins (D-160); memory by voice
  and off the record (D-161, D-162); where we left off (D-163); "why do you believe that?"
  (D-164); the morning briefing (D-166); sleep on it (D-165); findings that wait (D-167); FSRS
  memory tiers (D-132 to D-134); curiosity steering and Spotlight file search (baae533); a
  volume per speech engine (42173d0); Qwen3-TTS as an engine with the `jarvis` voice, one worker
  with every tool, `paths.folder_description` retired (e12afff).
- Round 8: the Mac app tools on main (Reminders, Calendar, Mail, Apple Music, Spotify), Chrome
  launched in the background, the owner's spoken yes for every send and delete, `config/local.yaml`
  loaded by itself, the configured name in the UI, screen look and typing, the pop-up panel and
  saved artifacts, echo cancellation, one core per worker, the
  steer queue, held results, one embedding per text, personality and a fluid voice, the literature
  review on feeling alive, several voices in a segment and character with several people (D-289,
  D-293, D-295, D-298, D-363 to D-370).

? Narration by code. Prompting shapes tool narration in round 9b; when prompts and learning leave it narrating, Denis weighs a code rule against the principle that model output reaches speech whole.

B11. **Yes after a send read-back.** Denis reports (2026-11-15 evening) that confirming a mail send with yes after the read-back still misbehaves; reproduce from data/logs/jarvis.log of that run and fix in a later round.


C10. **Call audio (study in research/notes/r11_call_audio.md).** Jarvis listens to a call app (Zoom, Teams, WhatsApp) as a second input through ScreenCaptureKit or a process tap, kept apart from the room microphone and labelled by source; its voice reaches the call acoustically through the speakers; a live call test decides whether a virtual microphone driver is ever needed.



C11. **Early reply from the full transcript.** At a pause whose end-of-turn probability crosses the lower threshold, the full-utterance transcription of the speech so far runs and System 1 starts on that text, adopting it when no speech followed; the full pass is measured on long utterances first.

C12. **Apple Books (read-only tools).** Workers list and search Denis's Books library (titles, authors, collections, reading progress from ~/Library/Containers/com.apple.iBooksX/Data/Documents/BKLibrary), read the books he added himself chapter by chapter (EPUBs and PDFs in ~/Library/Mobile Documents/iCloud~com~apple~iBooks/Documents, downloaded on demand when iCloud keeps them online only), and pull his highlights and notes (AEAnnotation). Store-bought books carry FairPlay DRM, so for them Jarvis reads the title, author, progress and annotations. The folders are readable from Jarvis's terminal today (checked 2026-11-17).

B14. **Heartbeat line names a book by title.** The heartbeat tick line shows a book source as its id (`book:<asset>#13`); it reads as the book title and chapter (e.g. "<book title>, ch. 13").

H16. **Speech starts as text streams.** Text-to-speech begins on the first words System 1 streams, without waiting for the first complete sentence, so the voice starts as soon as text appears.

H17. **Transcription streams by sentence.** Speech-to-text transcribes each sentence as soon as its full stop, question mark or exclamation mark arrives, and continues on the remainder, so a long utterance reaches System 1 sentence by sentence.

B15. **Held speech flushes under the controller lock.** Speech held during a reply runs its batch transcription inside the turn controller's lock, so events and ticks wait for that pass (about 100 ms for a few seconds of speech). A flush outside the lock keeps the order with echo listening (D-445).

B16. **Silence cuts at a stream start.** A silence cut picks a quiet stretch at least 1 s into the stream, so leftover silence from the previous cut never becomes the cut point (sentence_fixer.py silence_cut).
B17. **Run-on speech past the timed limit.** A stream with no 200 ms pause before `timed_s` keeps drifting word times until the next pause; a hard cut at `timed_s` in the quietest frame bounds it.

B18. **Pass replies that fail their schema.** The nightly faithfulness check (`SentenceVerdicts`) and the lessons capture pass (`CaptureResult`, a `None` category) fail Pydantic validation on some model replies; the live log shows 97 and 4 such failures. Each pass parses its reply defensively and retries once.

B19. **Structured passes answer through a result tool.** Each structured pass ends by calling a tool whose argument schema is its result, so the SDK validates the shape inside the model's own loop; this replaces parsing the final text and the corrective retry. Taken up when parse failures recur.

D-463 settles H15, B20 and B22; H9, H11, H12, H13, B12 and B21 left with macOS voice processing and the shutdown sleep.

H18. **Hearing timing, end to end (Denis, 2026-12-01).** Measure and shorten every wait between
    the owner's voice and Jarvis's response: the VAD onset (two frames, 64 ms), the 0.4 s
    `start_silence_s` before System 1 starts, the 0.15 s `transcript_lead_s`, and the muted wake,
    whose chime plays once the name classifier has the utterance's transcript, so a sentence
    spoken while muted hears the unmute chime at its end. The wake chime comes at the name.
