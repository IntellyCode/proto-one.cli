# Backlog

Ideas Denis has raised or accepted that are outside the current round. Each one waits for
evidence or a decision before it enters a plan. When a round adopts an item, the item moves to
that round's plan and its line here records the round.

## Open

1. **Curiosity agenda.** The heartbeat keeps a list of open questions from its findings and
   conversations, pursues the most promising one across the wiki each tick, writes a note, and
   opens new questions. A daily journal holds its reflections.
2. **Responder wiki lookup.** A cheap confined wiki search for the responder, so a simple question
   gets a wiki-grounded first answer without an Opus task. Round 2 gists cover part of this;
   measure first answers after round 2 before building it.
3. **Wiki CLAUDE.md digest for workers.** A short read-only digest of the wiki's own CLAUDE.md
   files (layout, page schemas, taxonomy) in the worker prompt, so workers navigate the wiki
   faster. Decide on measured worker tool calls.
4. **Directory CLAUDE.md for Jarvis's subagents.** When Jarvis later runs subagents inside a
   directory, they load that directory's CLAUDE.md and never its settings or permissions. Decide
   on measured performance.
5. **Echo cancellation and voice barge-in.** WebRTC AEC3 through livekit.rtc (D-020), then voice
   barge-in by default, backchannel filtering, uncensored pause labels and post-commit pause
   audio; macOS voice processing as the fallback. Needs Denis's loopback test.
6. **Several people in the room.** Denis, a second person and Jarvis in one conversation: speaker and
   face re-identification, per-person vocabulary, preferences, personality and address.
7. **A trained turn model.** Smart Turn fine-tuned on Denis's logged pauses, or a learned
   text-conditioned end-of-turn score.
8. **Workers with look.** Camera frames for Opus workers once the camera returns.
9. **Lessons nightly and weekly passes.** Sonnet, with single-item Opus escalation (D-024).
10. **Haiku transcript fix-up.** Only if the lexicon matcher leaves visible errors after use.
11. **Second voice engine.** A Kokoro adapter or a time-stretch step for speaking rate, since
    Pocket TTS has no speed setting.
12. **Initiative in daily life.** Once the camera returns, Jarvis asks, notices what is going on
    and takes part in the day, beyond answering questions. Not yet (Denis): it needs a lot of
    tuning, and the main risk is bombarding him with questions, so any design starts from strict
    restraint and rate limits.
13. **Sense of the working day.** Conversations end after 10 idle minutes, so Jarvis cannot yet
    say "we've been at this for five hours"; a sense of sessions across a day and of how long a
    topic has run over days. The exploration agents assess it.

14. **Chosen features from the round 2 exploration** (Denis, 2026-11-07; next round, not round 2).
    Sources: research/notes/feature_ideas_landscape.md, research/notes/feature_ideas_creative.md.
    - A. **Where we left off, and the working day.** Threads that span days: Jarvis picks up an
      unfinished thread, says what it read since, and knows how long you have worked today and
      on a topic across days. Denis: "amazing".
    - B. **"Why do you believe that?"** Spoken provenance on demand: the sources, gists and
      conversations behind a claim or a stance, also shown in the brain view.
    - C. **Morning briefing.** What Jarvis read and noticed overnight, in two minutes, with
      "curate for tomorrow". Needs silent reading during quiet hours.
15. **Tension ledger, generalised.** Denis wants it across every conversation and source, not only
    the wiki: contradictions, open disagreements, changes of mind, places where Jarvis and Denis
    disagree. Needs design thinking before it is planned.
16. **Three more chosen by Denis** (2026-11-07; next round, with A, B and C):
    - G. **Sleep on it.** "Think about that overnight": the question goes to a night queue, the
      quiet hours pursue it across sources, and the answer leads the morning briefing.
      Denis: "so cool".
    - H. **Findings that wait for their moment.** A finding or a finished worker result below the
      speak-now bar waits until the conversation reaches its topic ("that reminds me, I read
      something on Tuesday...") or until Denis asks "anything on your mind?", and expires with decay.
      Denis: "amazing".
    - I. **"What do you know about me?"** A spoken summary of what Jarvis holds about Denis,
      "forget that" and "correct that" by voice, and "off the record" conversations that skip
      memory and personality passes. Denis especially wants the corrections about him and
      off the record.
17. **Parked.** Ghost shelf of missing cited works, and the bridge to a second wiki author (wiki
    change watch, questions for them): useful for the wiki's owner, of no use to Denis now. Kept for later.
    Also considered: spoken debate and critique formats, the answer ladder with a learned depth
    dial, spaced resurfacing.

18. **Memory refinements left out of round 2.** Concept-delta stances (a stance updated when a
    concept gist changes), the decay interference rule, and link downscaling, all from
    research/notes/memory_v2.md; and a larger gist budget if the ~10 gists a day prove slow.

19. **A System 1 model.** A Jev-style fast typed decision model (open-source options surveyed in
    research/notes/system1_models.md) behind the System 1 port, for end of turn, interjection,
    routing, effort and later interpreting what Denis does. Next to features A, B and C.

20. **Brain view phase 2.** Live detail from new events: worker steps, memory recalls, spoken
    clauses, speech level, maintenance passes, appraisals and trait revisions, and history from
    the stores in each view (research/notes/ui.md).

21. **Remove real names before going public.** Real names, the owner's username and wiki path
    appear in about 110 files (notes, tests, docs, prompts, config, mockups, .claude/memory).
    Replace them with placeholders and keep the owner's values in config/local.yaml. Only if the
    repository goes public.
22. **System 1 decision port.** The typed decision seam from research/notes/mind_voice.md; today's
    rules stay until a Jev-style model (item 19) is adopted.

23. **Personality, style and way of speaking.** Making Jarvis smarter and more human in
    conversation, beyond round 2. Observed in Denis's first round-2 test: answers are honest and
    well reasoned but long, written-sounding and slightly deferential ; little curiosity back to Denis, little playfulness, the same measured register
    for a light question about its name as for a research question. Directions to study: spoken
    register and length by question type, questions back, humour and warmth through the evolving
    character, opinions offered with more conviction where the evidence allows, and how the
    character layer and the voice traits shape this over weeks. Examples live in
    research/notes/narration_v2.md.

24. **Jarvis learns where it lives.** At first start in a folder, Jarvis explores it (read-only),
    works out what it holds, and writes the deployment description that today comes from config
    (for example "two research wikis on economic ambiguity and political risk").

25. **Split the large files.** src/jarvis/sleep/sleep_agent.py (667 lines) and
    src/jarvis/character/character_pass.py (598 lines) into small one-responsibility classes, as
    done for the turn controller; remove the unread lexicon.evidence_confidence key.

26. **Two-stage keyword spotter for the muted path.** A cheaper wake path than the segment-gated
    Parakeet transcription of D-049: an openWakeWord-class KWS always on at about 2-5 % of one
    core, then one Parakeet batch pass over 3 s around a hit to confirm and trim the sentence.
    Before adoption, measure KWS recall on Denis's voice over the same 60-clip set used for the
    name gate and on a 10-minute video audio recording, and set the false-accept threshold from
    that measurement. The shipped path costs 49 % of one core on continuous speech and 32 % on
    pause-rich audio, with VAD under 0.4 %.
27. **Jarvis reloads itself.** Jarvis loads new code while it runs: either a reload inside the
    same process, or a fresh process that takes over the terminal it was started in, with the
    conversation, memory and calibration carried across. It serves fast development (edit, reload,
    keep talking), a clean start of a new conversation on request, and later self-improvement,
    where Jarvis proposes a change to its own code, Denis approves it, and Jarvis reloads into it.

## Adopted

- Round 2: text-first end-of-turn, dictionary, task-status fix, remember tool, consolidation
  schedule, responder framing, clause splitter, voice choice, single-line partials, wiki gists,
  evolving personality, brain-view interface (soc_die), README for a second user, commands that
  run without the wiki.
