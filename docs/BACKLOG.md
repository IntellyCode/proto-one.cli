# Backlog

Ideas Denis has raised or accepted that are outside the current round. Each one waits for
evidence or a decision before it enters a plan. When a round adopts an item, the item moves to
that round's plan and its line under Adopted records the round.

## Open

### Conversation and voice

1. **Echo cancellation and voice barge-in.** WebRTC AEC3 through livekit.rtc (D-020), then voice
   barge-in by default, backchannel filtering and post-commit pause audio; macOS voice processing
   is the fallback. Decided by Denis's loopback test.
2. **Learned end of turn and a System 1 model.** Smart Turn fine-tuned on Denis's logged pauses, a
   text-conditioned end-of-turn score, or a Jev-style fast typed decision model behind the
   System 1 port for end of turn, interjection, routing, effort and address. Decided by the logged
   ends of round 3's word-free baseline. Notes: research/notes/system1_models.md,
   research/notes/mind_voice.md.
3. **Language-independent fillers and backchannels.** The `words.filler` and
   `words.acknowledgment` lists give way to a learned or Claude-judged signal, so every language
   works alike.
4. **Two-stage keyword spotter for the muted path.** An always-on openWakeWord-class spotter with
   one Parakeet confirmation pass, cheaper than the segment-gated search of D-049. Decided by
   recall on Denis's voice.
5. **Haiku transcript fix-up.** A Haiku pass over transcripts, built when the lexicon matcher
   leaves visible errors after use.
6. **Personality, style and way of speaking.** Shorter, spoken-sounding answers, questions back,
   humour and conviction where the evidence allows, shaped by the character over weeks. Examples
   in research/notes/narration_v2.md.
6a. **A fluid voice across a conversation.** The voice's `<|nothing|>` weaker still, and its
   guidance framed as fluency over a whole conversation: the spoken lines read smooth and varied,
   free of stacked acknowledgements ("Yes, Denis, I agree. Denis, you're right."), with each turn
   carrying on from the last. Judged on logged conversations with the new "Mind sentence" and
   "Voice reply" lines.
6c. **What makes Jarvis feel alive: a literature review.** A deeper review of research on
   lifelike conversational agents (presence, timing, expressiveness, initiative, personality,
   memory in conversation) to find what Jarvis lacks; ends in a ranked list of directions.
7. **A better expressive TTS engine.** Qwen3-TTS replacing Pocket TTS. Denis leans to cloning
   `stuart_bell` with the 1.7B Base model (no style instructions); the alternative is a built-in
   voice with style instructions (CustomVoice or VoiceDesign). Facts in
   research/notes/r7_fast_qwen3tts.md. Unmeasured on this Mac: RAM at 4-bit and 8-bit (about 2 GB
   at 8-bit beside Parakeet), first-audio latency, real-time factor. Decided by a
   listening comparison against Pocket TTS with `stuart_bell`; each install needs Denis's approval.
8. **OpenAI's voice models as Jarvis's ears or mouth.** OpenAI's realtime voice models and
   speech-only models (transcription, speech with delivery instructions) against today's Parakeet
   and Pocket TTS: expressiveness, first-audio latency, word timestamps, cost per hour, privacy of
   audio leaving the Mac, offline behaviour. A speech-only use keeps Claude the only language
   model; a model that answers is a language model and needs Denis's decision on the model policy.
8a. **True rewind of a discarded first line.** Used if the `[Unspoken]` signal leaves the voice
   repeating or contradicting itself. The SDK branches a session by resuming a new CLI process at
   a chosen message (`resume`, `resume_session_at`, `fork_session`); measured 0.7 s reconnect, 1.7-1.9
   s to the first token, hidden while the owner keeps talking, and the branch forgets the dropped
   turn. It needs a transcript: an `InMemorySessionStore` with the SDK's temporary-folder resume
   (it copies the login itself), or Jarvis's own config folder in `data/claude` with one `/login`.

### People

9. **Several voices inside one segment.** An online diarizer (Nemotron 3 or Sortformer in
   mlx-audio), adopted when the recorded speaker corrections show segments holding two voices
   (research/notes/speaker_identity.md section 2).
10. **Character with several people.** Signals, humour outcomes and agency attributed per person,
    one global character, the owner's sessions weighted highest (research/notes/people.md 4.5).

### Memory and reading

12. **Memory that holds for years (study first, next after round 3).** A memory system robust to
    the facts Denis states and adaptable over years. Denis's thoughts, to examine as questions:
    some memories stay always in the conversation; the tiers follow the forgetting curve and use
    frequency, so strength from use and time decides what is always in, indexed or archived;
    rules hold regardless of use. The round maps the memory as built, studies the research
    (MemoryBank, Generative Agents, Letta core memory, A-MEM, LightMem, spaced repetition and
    ACT-R, long-horizon evaluation, corrections overriding old facts, contradictions, drift,
    growth and cost) and ends in a plan discussed with Denis. Two findings enter the study: no
    store holds standing promises, and memory kinds other than "past" skip the similarity floor.
    The study absorbs the refinements in research/notes/memory_v2.md (concept-delta stances, the
    decay interference rule, link downscaling, a larger gist budget) and the generalised tension
    ledger of contradictions, open disagreements and changes of mind across every conversation
    and source. Two more questions: how a preference about how Jarvis speaks ("say goodnight
    back", "be briefer") reaches the voice at once, since the voice reads only its style (the
    `Voice` section of core.md and the strongest voice traits, revised weekly) while preferences
    reach the mind; and whether style and memory stay two stores, including the fixed count of
    voice traits the style takes. And whether Claude Code skills have a place beside this memory:
    procedures written as skill files that workers or the mind load on demand, against keeping
    every learned procedure in memory. Round 7 built FSRS stability from spaced use, tiers by
    retrievability and pins (D-132 to D-134).
13. **Curiosity agenda.** The heartbeat keeps open questions from its findings and conversations,
    pursues the most promising one across the wiki each tick, writes a note, and opens new
    questions; a daily journal holds its reflections.
14. **Gists of an earlier root.** A gist keyed on the path of a page under an earlier root (for
    example `SomeWiki/wiki/sources/…`) takes the home-relative path of the same page, so the
    gist meets its page again.

### Interface and platform

20. **Brain view phase 2.** Live detail from new events (worker steps, recalls, clauses, speech
    level, passes, appraisals, trait revisions) on round 3's pages (research/notes/ui.md).
21. Adopted in round 7 (docs/PLAN_R7_E_HANDS2.md): places, remembered on the first start of a
    folder and found by words and meaning (D-123, D-124).
22. Adopted in round 7 (docs/PLAN_R7_E_HANDS2.md): the `reload` tool on the Ctrl+R path, and a
    worker's session opened for the owner from the work pane (D-126, D-127).

### Plugins

D1. **A DeepSeek tool (plugin, off by default).** Jarvis runs on Claude only; DeepSeek is a tool
   Jarvis can hand work to, the way the owner uses it, to save Claude usage on long execution
   work. `config/jarvis.yaml` ships it disabled; every DeepSeek setting (enable flag, base URL,
   model names per slot, API key) lives in `config/local.yaml`, which git ignores. The tool starts a
   Claude Code CLI session pointed at DeepSeek's Anthropic-compatible API through per-session
   environment variables (`options.env`), separate from the worker roles. A short probe first
   establishes which CLI features behave the same (tools, web search, caching). Denis
   (2026-11-13).

Q1. **Qwen3-TTS as a selectable engine (next round).** A `tts.engine: qwen` engine (0.6B Base
   8-bit cloning `stuart_bell`, reference encoded once at start) beside Pocket, switched in
   `config/local.yaml` and reloaded with Ctrl+R, for the owner's side-by-side listening test.
   Measured first audio 0.37 s against Pocket's 0.055 s (research/notes/r7_tts_measure.md).

### Agency

23. **Initiative and joining talk.** Jarvis takes part when the room talks among itself, and once
    the camera returns asks, notices what is going on and acts on its own in the day. Denis: not
    yet; the main risk is bombarding him with questions, so any design starts from strict
    restraint and rate limits.
24. **Workers with look.** Camera frames for Opus workers once the camera returns.
25. **Screen clicks by a fast decision model.** A Jev-style System 1 decision model (openJev, jevoS
    and their kind) reads the gridded screenshot and chooses where to click, measured for accuracy
    and speed against Haiku on the real screen. Meetings (Zoom, Google Meet, Teams) are rebuilt on
    this clicking once it holds; until then the automation set is Reminders, Calendar, Mail,
    Music, Spotify and Chrome. Denis (2026-11-14).
26. **Vision as one module: camera and screen.** One `vision` component owns the camera and the
    screen; models call one tool to see (the camera, the front window with its accessibility text,
    or the whole screen), and a capture can travel attached to the owner's turn. The screen grid and
    click tools leave the automation set, whose apps run through their scripting interfaces.
    Research: research/notes/r7_show.md section 2. Denis (2026-11-14).
27. **Showing things in a native pop-up.** A floating `NSPanel` holding a `WKWebView` that joins the
    active Space and floats over full-screen apps, showing SVG, HTML, animations, 3D (STL through
    three.js) and clickable content that workers produce ("sketch me a joint and show it to me");
    closed by voice or Esc. A headless Mac keeps the file and a Quick Look thumbnail. Research:
    research/notes/r7_show.md section 1 and the owner's note. Denis (2026-11-14).
28. **Text where the owner needs it.** Jarvis writes into the focused text field through
    accessibility (`kAXSelectedTextAttribute`), checks it landed, and falls back to the clipboard
    with a spoken Cmd-V. Research: research/notes/r7_show.md section 3. Denis (2026-11-14).
29. **Worker types Jarvis learns.** Jarvis keeps its own folder of worker types in its data, each a
    name, when to use it, and the skill text; System 1 names a type when it starts a task (the
    choices are read from that folder), and code places the type's text into the worker's system
    prompt, so the worker starts with it. Jarvis creates and refines types from its task history
    and the owner's corrections, the way memory forms; the owner can seed one from his own skills.
    Until then every worker carries every tool and System 1 chooses model and effort. Comes with
    the vision and pop-up work (items 26-28). Denis (2026-11-14). The four kind sheets of round 7,
    kept in research/notes/r7_worker_kind_sheets.md, are the seed text of the first types.
30. **Config cleanup.** `meeting.enabled` stays only in the local files of branches that carry meetings code;
    `config/local.yaml` loads by itself when present, with `--config` as an extra override (owner's
    decision pending). Denis (2026-11-14).

### Maintenance

25. **Retire the migration-only code.** These mechanisms carry the two existing installs (Denis's
    and a second user's) from the round-2 data to round 3. Delete them, with their tests, once both
    databases report schema version 5:
    - `memory/migrator.py`: the version-1, -2, -3 and -4 steps (`_rebuild` at line 218, the
      `memories` rebuild and the `links` drop with `RETIRED_TABLES` at line 40 and its count
      exemption at line 196; `ADDED_COLUMNS_V3`, `PEOPLE_TABLES_V3` and `OWNED_ROWS_V3` at lines
      56 to 90, the person columns with every old turn and memory made the owner's and shared;
      `CORRECTIONS_TABLE_V4` at line 90; `OWNER_NAME_V5`, `LEGACY_CONFIGS` and `legacy_owner` at
      lines 97 to 217, the owner name read from raw YAML; the `version == 0`, `version < 3` and
      `version < 4` branches of `_migrate` at lines 183 to 193). The snapshot-before-migration
      machinery (`_snapshot`, the row-count check) stays for future schema changes. With these
      steps gone, the `config_dir` parameter of `Migrator` (line 123), of `Database.open`
      (`memory/database.py:44`, `:117`) and of `MemoryStore.open` (`memory/memory_store.py:69`)
      leaves too.
    - The `owner.name` key lives in `config/local.yaml` until the first start after the
      migration; the migrator reads it from the raw YAML. The key is gone from
      `config/jarvis.yaml` and the config model, and `OwnerName` supplies the owner's name. Denis
      removes the owner key from `config/local.yaml` by hand after the first start migrates his
      database.
    - `lexicon/lexicon.py` at start: `_share_terms` (line 118, called at line 72) rewrites the
      owner's term rows as `shared` rows.
    - `turns/pause_sample.py:41`: re-reading closing marks from the stored tokens of pause rows
      logged before end-of-turn rule `eot-3`; `turns/end_of_turn_policy.py:37` to `:39`: the
      filter that drops the weights and thresholds of an earlier calibration file, and the
      default for its missing resume window; `turns/turn_calibration.py:38` to `:40`
      (`TurnCalibration.matches`): the rule-version check that retires a calibration file of an
      earlier rule version.
    - `turns/commit_sequence.py:387`, `turns/turn_recorder.py:81`, `:111` and
      `turns/interjection.py:60`: the `bridge_source` and `bridge_text` values written on every
      new turn, the `bridge_source` and `bridge_text` columns of `memory/schema.sql:19` to `:20`
      with `BridgeSource` (`contracts/literals.py:38`) and the two `TurnRecord` fields
      (`contracts/records/turn_record.py:37` to `:38`), and the `turn.bridge_text` join of the
      spoken record at `brain/context_assembler.py:257`: they carry the bridge lines of round-2
      turns, and round 3's turns write none.
    - `tests/memory/round_*_schema.sql`: the old schemas the migration tests start from
      (`tests/memory/round_2_schema.sql`).
    The round's documentation step checked this list against the code on 2026-11-10 and added
    the `Migrator` `config_dir` parameters, the calibration tolerance in
    `turns/end_of_turn_policy.py` and the bridge columns.
28. **Remove real names before going public.** Real names, the owner's username and the wiki path
    in about 110 files, the `denis` literals of the character schema included, move to
    placeholders and `config/local.yaml`. Applies when the repository goes public.
29. **Parked.** Ghost shelf of missing cited works; the bridge to a second wiki author (wiki
    change watch, questions for them); spoken debate and critique formats; the answer ladder with a learned
    depth dial; spaced resurfacing.
30. **Pass the turn's recall embedding to `FindingShelf.lines`.** A per-turn query embedding
    takes a median of 20.3 ms (95th percentile 21.1 ms) over 20 user-turn-length sentences,
    measured by `uv run python -I <scratchpad>/f2emb/time_query.py`
    (research/notes/r7_findings_threshold.md). The turn's recall already computes an embedding,
    and `FindingShelf.lines` takes that vector.
31. System 1's turn context sends only the `[Said aloud]` lines its session lacks (plan H
    question 3).
32. A steer taken before a reply's first utterance reports its thought `cut` while the steered
    answer is spoken; the thought returns to the queue and can be spoken again (plan H, step 1b;
    `tests/turns/test_spoken_reply.py` `test_a_steer_before_speak_cuts_at_the_first_read` pins
    today's behaviour).

## Adopted

- Round 2: text-first end-of-turn, dictionary, task-status fix, remember tool, consolidation
  schedule, responder framing, clause splitter, voice choice, single-line partials, wiki gists,
  evolving personality, brain-view interface (soc_die), README for a second user, commands that
  run without the wiki.
- Round 3 (docs/PLAN_ROUND3.md at commit 8580c10): the first line at the first pause, end of turn without word
  cues, tolerant config loading, several people in the room (voice identity, introductions,
  per-person memory and aliases, addressee, speaker corrections, the owner learned by name),
  addressed or mentioned, memory tiers for the mind, auto-mode workers, narration tempo, the UI
  redesign with honest state, expressive delivery and the second voice engine as its measurement.
- Round 6 (docs/PLAN_ROUND6.md at commit fbcd6af): item 21a, task results go to System 1 (D-085, built 2026-11-12).
- Round 7 (docs/PLAN_R7_B_CLEAN.md): P1 typed turns marked in the memory pass (D-101); P2 per-turn
  recall returns memories and `recall_deep` passes the privacy gate (D-102); P3 the log records
  events at INFO with words at DEBUG (D-103); item 27, the large pass classes split behind the
  same public surface (D-107); item 6b of docs/PLAN_R7_A_HEARING.md, a typed turn answered in text
  (D-098); item 8c of docs/PLAN_R7_A_HEARING.md, a committed turn carries its words (D-097).
- Round 7 (docs/PLAN_R7_D_MEMORY.md): item 8a, speaker labels anchored on the gallery with a band
  per person (D-130); item 8b, a speaker correction moves the stored turn (D-131); item 26, the
  lessons nightly and weekly passes (D-135).
- Round 7 (docs/PLAN_R7_C_HANDS.md): item 14, System 1 reads files with the read tools (D-115);
  item 22a, workers in any folder (D-111, D-114); item 22b, check-ups on running workers (D-119).
- Round 7 (docs/PLAN_R7_E_HANDS2.md): item 21, places with one line each, found by words and
  meaning, and the first-start survey (D-123, D-124); intentions held at a time or on a cue
  (D-125); item 22, the `reload` tool (D-127) and the owner stepping into a worker's session
  (D-126).
- Round 7 (docs/PLAN_R7_F_BACKLOG.md): item 0a, a second thought cuts into the sentence being
  spoken (D-160); item 11, memory by voice (D-161) and conversations off the record (D-162);
  item 15, where we left off and the working day (D-163); item 16, "why do you believe that?"
  (D-164); item 17, the morning briefing (D-166); item 18, sleep on it (D-165); item 19, findings
  that wait for their moment (D-167).
- Round 7 (docs/PLAN_R7_WV.md): item 30, `paths.folder_description` leaves; the mind learns what
  its root holds by reading it.
- Closed: the wiki CLAUDE.md digest in the worker prompt (worker prompts carry no CLAUDE.md text).
