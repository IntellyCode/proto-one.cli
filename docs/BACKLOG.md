# Backlog

Ideas Denis has raised or accepted that are outside the current round. Each one waits for
evidence or a decision before it enters a plan. When a round adopts an item, the item moves to
that round's plan and its line under Adopted records the round.

## Open

### Conversation and voice

0a. **Potential feature: a second thought cuts into the sentence being spoken.** Today a second
   thought lets the sentence already playing finish, then System 1 voices the correction. As a
   possible step, a serious second thought stops playback mid-sentence and System 1 corrects itself
   at once, the way a person breaks off ("...at seven, no wait, at six"). Denis (2026-11-13).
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
6b. **Typed in, typed out.** A turn typed at the keyboard gets its answer as text in the
   transcript, silent; a spoken turn gets a spoken answer. For a quiet place where Denis would
   rather type than speak.
6c. **What makes Jarvis feel alive: a literature review.** A deeper review of research on
   lifelike conversational agents (presence, timing, expressiveness, initiative, personality,
   memory in conversation) to find what Jarvis lacks; ends in a ranked list of directions.
7. **A better expressive TTS engine.** An engine that pronounces expressively by itself, clones a
   voice close to `stuart_bell`, streams fast first audio and fits the RAM ceiling. Decided by a
   listening comparison of Chatterbox, Qwen3-TTS and Kokoro (research/notes/expressive_tts.md);
   each install needs Denis's approval.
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

8a. **Speaker labels anchored on the gallery, with a band per person.** Agreed with Denis
   (2026-11-12, "Yes use that!"): the design in research/notes/speaker_tracks_design.md. A run that
   clears its person's own band takes that person's label at any length; short unclear runs join
   only a track they match; tracks merge only when the gallery agrees; the identity pass fits one
   band per person. On a three-voice recording it labels 23 of 23 clear runs against 7 today
   (research/notes/speaker_split_real.md, speaker_tracks_trace.md).
8c. **A committed turn stored with empty text.** A turn committed on
   hold_expired was stored with text '' while the live transcript held "You send an email on my
   behalf to my colleague"; the mind received an empty turn. Trace the final transcript of that path.
8b. **The memory pass catches misattributions.** A prompt rule for the memory pass
   (`sleep_ingest.md`): "Like any listening system, Jarvis sometimes mishears words and attributes
   a line to the wrong person. Read the conversation for corrections of either kind, a person
   saying a line was theirs or someone correcting a word, and consolidate the memories with the
   corrected words and speakers." Today a speaker correction fixes only the voiceprint galleries,
   in the nightly identity pass; the stored turn keeps its first speaker.
9. **Several voices inside one segment.** An online diarizer (Nemotron 3 or Sortformer in
   mlx-audio), adopted when the recorded speaker corrections show segments holding two voices
   (research/notes/speaker_identity.md section 2).
10. **Character with several people.** Signals, humour outcomes and agency attributed per person,
    one global character, the owner's sessions weighted highest (research/notes/people.md 4.5).
11. **"What do you know about me?"** A spoken summary of what Jarvis holds about the person
    asking, "forget that" and "correct that" by voice, and "off the record" conversations that
    skip memory and personality passes. Builds on the per-person memory.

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
    every learned procedure in memory.
13. **Curiosity agenda.** The heartbeat keeps open questions from its findings and conversations,
    pursues the most promising one across the wiki each tick, writes a note, and opens new
    questions; a daily journal holds its reflections.
14. **Responder wiki lookup.** A cheap confined wiki search for the mind, so a simple question
    gets a grounded first answer without an Opus task. Decided by measured first answers.
15. **Where we left off, and the working day.** Jarvis picks up an unfinished thread across days,
    says what it read since, and knows how long Denis has worked today and on a topic. Denis:
    "amazing".
16. **"Why do you believe that?"** Spoken provenance on demand: the sources, gists and
    conversations behind a claim or a stance, also shown in the brain view.
17. **Morning briefing.** What Jarvis read and noticed overnight, in two minutes, with "curate for
    tomorrow". Needs silent reading during quiet hours.
18. **Sleep on it.** "Think about that overnight": the question goes to a night queue, the quiet
    hours pursue it across sources, and the answer leads the morning briefing. Denis: "so cool".
19. **Findings that wait for their moment.** A finding below the speak-now bar waits until the
    conversation reaches its topic or Denis asks "anything on your mind?", and expires with
    decay. Denis: "amazing".

### Privacy

P1. **Typed turns in memory.** Check how the memory pass treats typed turns; a typed line enters
    memory only when attributed to a named person.
P2. **Typed lines and stored turns.** Per-turn recall (`memory/retriever.py` `_candidates`,
    `with_turns=True`) searches the raw turns of past conversations beside the memories, and the
    privacy gate checks memories only. This hybrid recall comes from an earlier round's memory
    design, with no recorded decision behind it. Agreed with Denis: per-turn recall becomes
    memories only, since a working memory pass quotes what matters; the archive of past turns
    stays reachable through `recall_deep` when the mind searches deliberately. First measure how
    often a past turn is the only source of a useful recall.
P3. **Logs and privacy.** The log file records at DEBUG today, words included; levels and what
    the muted path writes are revisited here.

### Interface and platform

20. **Brain view phase 2.** Live detail from new events (worker steps, recalls, clauses, speech
    level, passes, appraisals, trait revisions) on round 3's pages (research/notes/ui.md).
21. **Jarvis learns where it lives.** At first start in a folder, Jarvis explores it read-only and
    writes the deployment description that comes from config today.
22. **Jarvis reloads itself.** New code loads while Jarvis runs, in process or by a fresh process
    taking over the terminal, with conversation, memory and calibration carried across; later the
    path for self-improvement Denis approves.

### Agency

22b. **Check-ups on running workers.** System 1 and System 2 look in on running workers at
   intervals, notice one that waits on a script or a command without end, and unblock or stop it.
   Denis (2026-11-12): agents sometimes write scripts and wait on them indefinitely; the main agent
   and the System 2 model check, unblock and so on.
22a. **Workers in other folders.** A config list of folders Jarvis may work in beside the wiki;
   `start_task` takes a directory from that list, and read confinement and auto-mode writing apply
   to it. Today every worker runs in the wiki folder only (`workers/task_worker.py:65,68`).
23. **Initiative and joining talk.** Jarvis takes part when the room talks among itself, and once
    the camera returns asks, notices what is going on and acts on its own in the day. Denis: not
    yet; the main risk is bombarding him with questions, so any design starts from strict
    restraint and rate limits.
24. **Workers with look.** Camera frames for Opus workers once the camera returns.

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
26. **Lessons nightly and weekly passes.** Sonnet, with single-item Opus escalation (D-024).
27. **Split the large files.** `sleep/sleep_agent.py` and `character/character_pass.py` into small
    one-responsibility classes.
28. **Remove real names before going public.** Real names, the owner's username and the wiki path
    in about 110 files, the `denis` literals of the character schema included, move to
    placeholders and `config/local.yaml`. Applies when the repository goes public.
29. **Parked.** Ghost shelf of missing cited works; the bridge to a second wiki author (wiki
    change watch, questions for them); spoken debate and critique formats; the answer ladder with a learned
    depth dial; spaced resurfacing.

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
- Closed: the wiki CLAUDE.md digest in the worker prompt (worker prompts carry no CLAUDE.md text).
