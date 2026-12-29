# Backlog

Paths under `research/`, `plans/` and `.claude/`, commit ids and the tag
`full-jarvis-2026-11-26` cited in this file name the private development record.

Ideas Denis has raised or accepted that wait outside the current round. Each one waits for
evidence or a decision before it enters a plan. When a round adopts an item, the item moves to
that round's plan.

## Open

### Bugs

B2. **The Qwen crackle's root cause.** The cause is read from the live per-clause gap and
    underflow logs. Denis (2026-11-14).
B10. **The large Qwen voice.** The 1.7B model loads at 3.18 GB of MLX memory with a 4.72 GB peak
    and runs at real-time factor 1.11 on this Mac (HANDS live check, 2026-11-15); `tts.qwen_size:
    small` stays the setting while live speech needs real time and the 6 GB local ceiling holds.

B18. **The values of a Safari form.** `safari_submit` shows the values of a form in its preview,
    passwords hidden.

### Vision and presence

V1. **The camera as a tool.** Models call one tool to see the world through the camera, beside
    face identification; a capture can travel attached to the owner's turn. Open questions from
    Denis: whether the last couple of seconds travel with a turn, and whether a Jev model controls
    it. The screen is the `mac` component's screen set. Denis (2026-11-14).
V4. **Jev-style fast decision models.** A one-forward-pass typed decision model (openJev, jevoS and
    their kind) beside System 1, for faster replies and for decisions such as end of
    turn, interjection, routing, effort, address, and where to click on a gridded screenshot,
    measured for accuracy and speed against Haiku. Meetings (Zoom, Google Meet, Teams) are built
    on such clicking once it holds. Notes: research/notes/system1_models.md,
    research/notes/mind_voice.md. Denis (2026-11-14).
V5. **One Jarvis across devices.** Denis's question: Jarvis runs on a Mac mini at home and still
    works with what he does on his laptop; its code and memory move between devices, a distilled
    version travels with him, and both cases hold when he is home and working on his computer.
V6. **Brain view phase 2.** Live detail from new events (agent steps, clauses, speech level,
    reflector runs) on the views (research/notes/ui.md); an experimental branch.

### Agency and channels

C1. **Meetings.** Jarvis sits in a call like in a room and speaks when addressed; Zoom first.
    A first build is parked on the branch `exp/meetings`; Chrome is a likely route. Denis (2026-11-14).
C2. **Email to Jarvis.** A dedicated Jarvis account that accepts mail only from Denis by
    forwarding; secret leakage is the open risk. Denis creates the account himself.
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
    Today: one memory file and threads (D-498, D-557); the study of years is open.
L3. **Curiosity agenda.** The heartbeat keeps open questions from its findings and conversations,
    pursues the most promising one each tick, writes a note, and opens new questions; a daily
    journal holds its reflections.
    Today: the heartbeat has left with the full Jarvis; the idea is open.
L8. **Progress keeper (Denis, 2026-12-02).** An agent of the self-improvement loop that does no
    work, research or reading of its own: it holds the history of decisions, with when and why
    each was made, keeps the decisions of docs/decisions/ loaded up to a standing depth, and places the relevant
    history beside every finding the other agents produce. Code puts that history in front of each
    step of the loop, so a finding is always read against the decision behind it.
### Conversation and hearing

H3. **Two-stage keyword spotter for the muted path.** An always-on openWakeWord-class spotter with
    one Parakeet confirmation pass. Decided by recall on Denis's voice.
H4. **Haiku transcript fix-up.** A Haiku pass over transcripts, built when the lexicon matcher
    leaves visible errors after use.
H5. **OpenAI's voice models as ears or mouth.** Realtime and speech-only models against Parakeet
    and the local TTS: expressiveness, latency, word timestamps, cost, privacy, offline use. A
    model that answers needs Denis's decision on the model policy.
H14. **Playback headroom.** Three 20 ms buffers of headroom are checked for crackle in a long
    answer while an agent runs.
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
    Today: the opener at the start of a turn is built as the reflex, off by default; hums while he
    speaks are open.

### Maintenance

M5. **Parked.** Ghost shelf of missing cited works; the bridge to a second wiki author (wiki
    change watch, questions for them); spoken debate and critique formats; the answer ladder with a learned
    depth dial; spaced resurfacing.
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
P8. **Bugs seen live, 2026-11-26:** self-interruption at the
    first reply after start (canceller not yet adapted).

? Narration by code. Prompting shapes tool narration in round 9b; when prompts and learning leave it narrating, Denis weighs a code rule against the principle that model output reaches speech whole.

B11. **Yes after a send read-back.** Denis reports (2026-11-15 evening) that confirming a mail send with yes after the read-back still misbehaves; reproduce from data/logs/jarvis.log of that run and fix in a later round.

C10. **Call audio (study in research/notes/r11_call_audio.md).** Jarvis listens to a call app (Zoom, Teams, WhatsApp) as a second input through ScreenCaptureKit or a process tap, kept apart from the room microphone and labelled by source; its voice reaches the call acoustically through the speakers; a live call test decides whether a virtual microphone driver is ever needed.

H16. **Speech starts as text streams.** Text-to-speech begins on the first words System 1 streams, without waiting for the first complete sentence, so the voice starts as soon as text appears.

B16. **Silence cuts at a stream start.** A silence cut picks a quiet stretch at least 1 s into the stream, so leftover silence from the previous cut never becomes the cut point (sentence_fixer.py silence_cut).
B17. **Run-on speech past the timed limit.** A stream with no 200 ms pause before `timed_s` keeps drifting word times until the next pause; a hard cut at `timed_s` in the quietest frame bounds it.

H18. **Hearing timing, end to end (Denis, 2026-12-01).** Measure and shorten every wait between
    the owner's voice and Jarvis's response: the VAD onset (two frames, 64 ms), the 0.4 s
    `start_silence_s` before System 1 starts, the 0.15 s `transcript_lead_s`, and the muted wake,
    whose chime plays once the name classifier has the utterance's transcript, so a sentence
    spoken while muted hears the unmute chime at its end. The wake chime comes at the name.

## Built since they were raised

WhatsApp (C3), Apple Books (C12), System 1 starting at every pause (C11), sentence-wise
transcription of long speech (H17) and the session rewind (H6).
