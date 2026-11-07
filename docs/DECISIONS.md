# Decisions

Each entry records one choice that shapes the project or the machine it runs on: an architecture
choice, a dependency, a Homebrew or system-level change. Agents append an entry before acting on
such a choice and leave the status at "pending Denis's review" until Denis changes it.

## Template

**Date:** YYYY-MM-DD

**Decision:** The question being settled, in one line.

**Chosen option:** The option taken.

**Alternatives considered:**
1. First alternative.
2. Second alternative.

**Reason:** One line.

**Status:** pending Denis's review

---

## D-001 Turn-taking System 1 for the thin slice

**Date:** 2026-11-06

**Decision:** Which fast decision layer ends Denis's turn in the thin slice.

**Chosen option:** Silero VAD + Smart Turn v3 (ONNX, local) + a gaze and blendshape fusion rule
(docs/ARCHITECTURE.md 3.7.2), with every pause and its per-tick inputs logged to the `pauses` table
for a later Laya fine-tune.

**Alternatives considered:**
1. Hosted Jev (TypeSafe AI): calibrated zero-shot decisions in 240 to 360 ms, needs an API key and a
   waitlist place.
2. Laya 421M zero-shot on device: measured 186 ms per question on CPU, accuracy near chance (0.36
   against 0.32 random) until fine-tuned.

**Reason:** Runs today with local models only and produces the labelled pause log a fine-tune needs.

**Status:** pending Denis's review

---

## D-002 Vision routing

**Date:** 2026-11-06

**Decision:** What visual understanding runs locally and what goes to Claude.

**Chosen option:** Local models analyse the human only (MediaPipe face at 15 Hz, pose at 2 to 3 Hz,
affect, and an owner check in phase 2); scenery goes to Claude through the SDK as camera frames,
several per request. A small image encoder (MobileCLIP-S0 or SigLIP base, hundreds of MB) for
scene-change gating is phase 2.

**Alternatives considered:**
1. A local vision-language model (Qwen3-VL-2B 4-bit, about 2 GB, 1.5 to 3 s per frame).
2. Human analysis only, with no scene understanding.

**Reason:** Keeps Claude the only language model and the local stack near 3.4 GB.

**Status:** pending Denis's review

---

## D-003 Memory writers

**Date:** 2026-11-06

**Decision:** Which component writes which memory kinds.

**Chosen option:** The lessons consolidator is the sole writer of `preference` and `lesson`
memories; the sleep agent is the sole writer of every other kind. `MemoryRepository.apply` enforces
it. The two passes read the same conversation independently and run in parallel.

**Alternatives considered:**
1. One sleep agent writing every kind, lessons included.
2. The sleep agent extracting preferences and lessons and handing them to the consolidator as
   observations.

**Reason:** One writer per kind keeps each item's history in one place, and parallel passes keep the
two components decoupled.

**Status:** pending Denis's review

---

## D-004 Model routing by task nature

**Date:** 2026-11-06

**Decision:** Which Claude model serves which work.

**Chosen option:** Haiku for the live voice (responder, bridge, quick answers, routing); Opus for
every outward-facing task with effort low, medium or high by difficulty; Sonnet for internal
self-maintenance (sleep agent, lessons consolidator, heartbeat), escalating single flagged items to
Opus with a logged record. Effort is per client, so each worker and pass opens its own client.

**Alternatives considered:**
1. Opus as the conversational responder with a Haiku fast path (Bridge's first topology).
2. Sonnet as the conversational responder (0.5 s faster first clause than Opus).

**Reason:** Keeps first audio low while every substantive answer comes from the strongest model.

**Status:** pending Denis's review

---

## D-005 Bridge clip bank

**Date:** 2026-11-06

**Decision:** Whether pre-rendered bridge clips play while Claude prepares the answer.

**Chosen option:** The clip bank exists behind `bridge.clip_bank`, default `false`; the primary
bridge is a speculative Haiku sentence generated from the partial transcript.

**Alternatives considered:**
1. Clip bank as the primary bridge (first audio 0.37 s, canned phrases).
2. No bridge at all (first audio about 1.9 s).

**Reason:** Denis dislikes canned speech; generated words reach first audio at about 0.45 s on a
prefetch hit.

**Status:** pending Denis's review

---

## D-006 TTS voice

**Date:** 2026-11-06

**Decision:** Which TTS engine and voice Jarvis speaks with.

**Chosen option:** Pocket TTS 4.0.1 as the default engine (first audio 0.07 to 0.12 s, stop in
54 ms, 0.91 GB), with `tts.engine` and `tts.voice` as config values. Denis chose the voice
`stuart_bell` on 2026-11-07 after listening to the 27 samples in `research/voice_samples/pocket/`.
Samples are in `research/voice_samples/` for Denis to listen to.

**Alternatives considered:**
1. Kokoro-82M via mlx-audio (first audio 0.33 to 0.44 s, stops only between clauses, 54 voices).
2. Kyutai TTS 1.6B (true text streaming; needs a Python 3.12 environment because moshi-mlx does
   not install on 3.13).

**Reason:** Lowest measured first-audio latency and the only measured engine with a mid-clause stop.

**Status:** pending Denis's review

---

## D-007 Responder session per conversation

**Date:** 2026-11-06

**Decision:** How long one Haiku responder session lives and where the self-model goes.

**Chosen option:** One `ClaudeSDKClient` session per conversation; its system prompt carries
`core.md`, the voice and routing contract, the session self-model and the previous conversation's
summary; per-turn context (time, perception, tasks, memories, scoped principles) arrives through the
`UserPromptSubmit` hook. The next session pre-connects when a conversation ends.

**Alternatives considered:**
1. One long-lived session for days, with the whole self-model injected every turn.
2. A fresh `query()` per turn with the history rebuilt from memory.

**Reason:** Bounds session history growth and lets the self-model change between conversations.

**Status:** pending Denis's review

---

## D-008 Worker results spoken verbatim

**Date:** 2026-11-06

**Decision:** Who writes the words when an Opus worker's answer is spoken.

**Chosen option:** The worker returns `speech` (at most four spoken sentences) and `detail`; the
turn controller speaks `speech` unchanged through `propose_speech()`, and the responder sees it in
its next per-turn context. Heartbeat proposals carry an instruction that the responder phrases.

**Alternatives considered:**
1. The Haiku responder rephrases every worker answer (adds about 1.1 s and a rewording risk).
2. Opus text deltas stream straight into TTS while the worker runs.

**Reason:** Keeps facts exactly as Opus wrote them at zero added latency.

**Status:** pending Denis's review

---

## D-009 Echo handling in the thin slice

**Date:** 2026-11-06

**Decision:** How Jarvis keeps from hearing itself through the laptop speakers.

**Chosen option:** Half-duplex: the microphone is muted while either player lane is active and for
300 ms after; barge-in is an empty Enter in the terminal. Voice barge-in exists behind
`audio.voice_barge_in`, default `false`.

**Alternatives considered:**
1. macOS voice processing on one `AVAudioEngine` through pyobjc (phase 2 spike; cancellation quality
   unmeasured).
2. speexdsp acoustic echo cancellation with the TTS stream as reference.

**Reason:** Every surveyed project with open-mic barge-in through speakers reported self-interruption.

**Status:** pending Denis's review

---

## D-010 Pose model

**Date:** 2026-11-06

**Decision:** Which local model supplies body keypoints for presence and activity.

**Chosen option:** MediaPipe Pose Landmarker lite (Apache-2.0, 20 ms per frame measured, shares the
MediaPipe runtime with the face model).

**Alternatives considered:**
1. YOLO11n-pose via ultralytics (AGPL-3.0, about 0.6 GB with torch, unmeasured here).
2. Apple Vision body pose through pyobjc (Neural Engine, untested).

**Reason:** Measured on this machine, permissive licence, one runtime for face and pose.

**Status:** pending Denis's review

---

## D-011 Owner face embedding storage

**Date:** 2026-11-06

**Decision:** Where the owner's face embedding lives once the owner check is built (phase 2).

**Chosen option:** Deferred; the thin slice sets `identity` to `None`. Denis decides the storage
before phase 2 starts.

**Alternatives considered:**
1. Fernet-encrypted file under `data/` with the key in the macOS Keychain via `keyring` (Iris's
   proposal; touches the Keychain, which CLAUDE.md keeps untouched).
2. Plain `.npy` file under `data/vision/`, protected by file permissions only.

**Reason:** Both options touch a rule Denis owns: the Keychain rule or the protection of biometric data.

**Status:** pending Denis's review

---

## D-012 Claude CLI configuration directory

**Date:** 2026-11-06

**Decision:** Where the Claude CLI keeps login and SDK transcripts for Jarvis.

**Chosen option:** `claude.config_dir` unset by default: Jarvis uses Denis's existing login and the
SDK writes transcripts to `~/.claude/projects/`; stateless roles set
`CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`. Setting `claude.config_dir: data/claude` keeps everything in the
repository after Denis runs `CLAUDE_CONFIG_DIR=data/claude claude auth login` himself.

**Alternatives considered:**
1. Repo-local `data/claude` from the start (needs a new login, which creates a Keychain item).
2. Disable transcripts for every role, including the responder.

**Reason:** "All state under data/" and "Keychain untouched" conflict here; Denis decides.

**Status:** pending Denis's review

---

## D-013 Process model

**Date:** 2026-11-06

**Decision:** How Jarvis is split into processes and threads.

**Chosen option:** One Python process: an asyncio loop for orchestration, dedicated threads for STT,
TTS, vision and SQLite, PortAudio callback threads, and one Claude CLI child process per SDK client.

**Alternatives considered:**
1. Five processes (audio, core, speech, vision, sleep) over local sockets (Scout's layout).
2. Vision in a spawned subprocess from the start.

**Reason:** Fewest moving parts; the ports keep a later move of vision into a subprocess local to one
package.

**Status:** pending Denis's review

---

## D-014 Embedding runtime

**Date:** 2026-11-06

**Decision:** Which library runs the local text embedding model.

**Chosen option:** fastembed 0.9.1 (ONNX Runtime) with `nomic-ai/nomic-embed-text-v1.5`, 768-d.

**Alternatives considered:**
1. sentence-transformers on torch MPS with the same model.
2. Qwen3-Embedding-0.6B (1024-d, multilingual, about 1.7 GB with runtime).

**Reason:** Smallest resident footprint and one runtime shared with VAD and Smart Turn.

**Status:** pending Denis's review

---

## D-015 Scene frames to Claude in the thin slice

**Date:** 2026-11-06

**Decision:** Whether the thin slice lets Claude see the scene, or only the local human-state record.

**Chosen option:** The thin slice includes it. `VisionService.recent_frames(n)` keeps up to 8 recent frames in memory (about 5 s, long side at most 768 px, never written to disk), and the responder gets a `look` tool that sends one or several of those frames to Claude as images. Opus workers receive the tool in phase 2.

**Alternatives considered:**
1. Phase 2 only, as PLAN.md first scheduled it; the thin slice sees the human-state record alone.
2. A frame attached automatically to every turn (costly and mostly redundant).

**Reason:** Denis asked for scenery to go to Claude as frames, several per request; on-demand keeps cost bounded.

**Status:** pending Denis's review

---

## D-016 Claude.ai connectors excluded from Jarvis sessions

**Date:** 2026-11-07

**Decision:** Whether Jarvis's SDK sessions load the claude.ai connector servers attached to Denis's account (Claude Docs, Gmail, Google Calendar).

**Chosen option:** Excluded. Every session sets `strict_mcp_config=True` and `ENABLE_CLAUDEAI_MCP_SERVERS=false`; only Jarvis's in-process tools load. Measured effect: a Sonnet wiki read costs $0.022 (from about $0.21), a heartbeat tick $0.015.

**Alternatives considered:**
1. Load the connectors and rely on the tool allowlist to deny them (about 41.6k extra tokens per session, cache broken on the second call).
2. Load only selected connectors such as Calendar for a later phase where Jarvis reads email and schedule.

**Reason:** The thin slice is read-only over the wiki; connectors add cost and put email and calendar tools in reach.

**Status:** pending Denis's review

---

## D-017 Camera off and unreachable in round 2

**Date:** 2026-11-07

**Decision:** Whether any command line or config file can start the camera in the current stage.

**Chosen option:** The camera stays off and unreachable. `--no-camera` is removed, `vision.enabled`
is `false`, and `JarvisApp` takes a keyword `vision: bool = False` that the CLI never passes, so an
override file enabling vision starts nothing. Vision code and tests stay in the repository; the
`look` tool is offered only when frames exist; `fetch-models` leaves vision out of its default set.

**Alternatives considered:**
1. Keep the camera on by default with `--no-camera` (round 1).
2. Camera off by default, enabled by config (`vision.enabled: true`).

**Reason:** Gaze cues proved unstable for turn-taking in Denis's test.

**Status:** decided by Denis

---

## D-018 Default voice and pace

**Date:** 2026-11-07

**Decision:** Which voice Jarvis speaks with and how its pace is tuned.

**Chosen option:** Pocket TTS voice `stuart_bell` (calm British). Pocket TTS 4.0.1 has no speed
parameter, so trailing silence per clause is the pace lever: `tts.frames_after_eos: 2` (160 ms,
from the default 240 ms; 400 ms on short clauses becomes 160 ms). The clause splitter rule (D-032)
removes most mid-sentence clause tails. Supersedes the voice part of D-006.

**Alternatives considered:**
1. A faster measured voice (`alba` or `peter_yearsley`, 2.64 words/s against 2.23 for `stuart_bell`).
2. Phase-vocoder time stretch of every clause with librosa (whole-buffer, adds latency and artefacts).

**Reason:** Denis chose the voice; trailing silence is the one pace control the engine exposes.

**Status:** decided by Denis

---

## D-019 Audio-only end of turn: hazard over silence

**Date:** 2026-11-07

**Decision:** How Jarvis tells a thinking pause from the end of Denis's turn with the camera off.

**Chosen option:** The policy of `research/notes/turn_taking_v2.md` R1 to R4 (docs/ARCHITECTURE.md
3.7.2): a fused end probability `p_end` from Smart Turn, the last raw Parakeet token class, question
form, utterance length, final pitch slope and energy drop, mapped to a required silence between
`t_min_ms` 600 and `t_max_ms` 2500, with `t_hold_ms` 3000 after a filler, conjunction or
preposition. Silence is clocked from the VAD stop. Every threshold is a config value; a code job
(`TurnCalibrator`, daily and `jarvis calibrate`) fits a per-pause logistic model and chooses
thresholds by replaying the pause log under the false-commit budget, moving each by at most 150 ms
and inside its config bound, once 150 pauses with 20 resumes exist. A `patient` mode (`--patient`)
commits only at 3 s and records pause audio, which gives uncensored labels. The three pause-log
defects are fixed: the resume check runs in every state with censoring recorded, the microphone
mutes per block during playback and abandons an utterance open at that moment, and punctuation
tokens leave word end times unchanged. Prompts carry no timing logic. Commit modes reuse the
existing `EndOfTurnMode` values, so the `turns` table keeps its CHECK.

**Alternatives considered:**
1. Longer fixed audio-only commit delays on the round-1 fusion rule (no lexical hold; "answers and"
   still commits on Smart Turn's 0.963).
2. A trained end-of-turn model now (the LiveKit detector's licence excludes standalone use; Smart
   Turn fine-tuning needs pause audio that only this round starts to record).

**Reason:** Smart Turn separates Denis's pauses cleanly except trailing conjunctions and complete-sounding clauses, which the last token and a 600 ms floor cover.

**Status:** pending Denis's review

---

## D-020 Echo cancellation deferred to phase 2b

**Date:** 2026-11-07

**Decision:** Whether round 2 adds acoustic echo cancellation so Jarvis hears Denis while it speaks.

**Chosen option:** Phase 2b. Round 2 keeps half-duplex and builds the seam: `SpeechInput` takes a
`playing` callable and gates each block on it, which is the point where a canceller's capture path
and the player's render tap plug in (docs/ARCHITECTURE.md 2.5). Phase 2b adds WebRTC AEC3 through
`livekit.rtc.AudioProcessingModule` (Apache-2.0, arm64 wheel, a release at least two weeks old)
after Denis approves the dependency and runs the loopback acceptance test of turn_taking_v2.md R5.

**Alternatives considered:**
1. Add `livekit` now and enable AEC untested on real speakers.
2. macOS voice processing (VPIO) through pyobjc `AVAudioEngine` (larger change, device side effects,
   no file-only test path).

**Reason:** The canceller needs a dependency decision and a hardware test that only Denis can run.

**Status:** pending Denis's review

---

## D-021 Lexicon: greedy decoding plus a post-hoc matcher

**Date:** 2026-11-07

**Decision:** How Parakeet transcripts come to spell Denis's names and terms correctly.

**Chosen option:** Greedy decoding stays; a matcher runs once on each final transcript in
`SpeechInput.flush` (on the loop, after the batch pass): exact canonical or known term protects,
blocked span protects, active alias replaces, then a phonetic and spelling score over active terms
(cost 0.55 spelling + 0.45 phonetic, threshold 0.30, 0.12 for ordinary words). Partials stay raw;
filler tokens stay untouched. Storage is a seed file `config/lexicon.yaml` plus tables
`lexicon_terms`, `lexicon_aliases`, `lexicon_events` and `lexicon_revisions` in `data/jarvis.db`,
each with a `person_id` column (default `owner`). The responder session prompt carries one line of
active terms. No Haiku fix-up pass. Measured: 101 of 126 term occurrences right, 0 wrong, 0 control
sentences changed, 0.58 ms (research/notes/lexicon.md 4.3).

**Alternatives considered:**
1. The parakeet-mlx word booster under beam decoding (112 of 126, but +0.24 s median, final
   punctuation lost in 45 % of utterances, slower than real time when streaming).
2. A Haiku clean-up pass over each final transcript.

**Reason:** Greedy keeps the punctuation the end-of-turn policy and Claude read; the matcher adds under a millisecond.

**Status:** pending Denis's review

---

## D-022 Lexicon curation by Sonnet with canonical terms and evidence-backed aliases

**Date:** 2026-11-07

**Decision:** Who decides that a misheard form maps to a term, and how entries are accepted and retired.

**Chosen option:** Canonical entries are correct spellings drawn only from authoritative sources:
the seed file, wiki front matter and titles, the owner's typed text, an explicit
`lexicon_correct` call, or a wiki page title an answer cited. Misheard forms are aliases. The light
pass runs `LexiconCurator`: code selects evidence spans (low token confidence, a fuzzy correction,
an unknown word, a repetition or correction by the owner), one Sonnet low query decides each span
(canonical term, signal, confidence), and code applies guards and rules. An alias becomes active
after observations in two conversations at confidence 0.7 or more, or at once on an explicit
correction; two undos retire it, and a twice-undone fuzzy mapping becomes a blocked alias that
protects the span. Guards refuse single ordinary words, fillers, spans under 3 letters or over 3
words, normalised Levenshtein above 0.65, spans equal to another term, and spans the owner typed.
Every decision is a `lexicon_revisions` row with its evidence turn ids.

**Alternatives considered:**
1. Code-only learning from repeated fuzzy hits (cannot tell a misheard name from an ordinary word).
2. Haiku as the curator (the judgement joins transcript, answer and wiki evidence, which is beyond a
   small clear check).

**Reason:** The evidence for an alias lives in how the conversation resolved the word, which needs Claude's reading, while the guards stay in code.

**Status:** pending Denis's review

---

## D-023 Wiki gists as a memory kind

**Date:** 2026-11-07

**Decision:** How Jarvis keeps a human-like memory of what it read in the wiki.

**Chosen option:** Kind `gist`, one per wiki page, two paragraphs of 60 to 170 words naming who wrote
the work, when, what it is and why it matters; names and years kept, other numbers as words of
magnitude; concept gists act as frames that work gists relate to (defines, extends, applies,
challenges). Sonnet writes from the page text, Haiku checks every sentence against the page, the
sleep agent stores; each gist carries the page path and the hash it was verified against. At most
2 gists and 450 tokens enter a turn, in their own `[gists]` slot at cosine 0.70 or more; caps of 40
concept and 160 work gists; gists stay out of the session prompt. Gists come from heartbeat reads
and from pages workers read for Denis (at most 3 per task). Spaced reviews at 1, 3, 9, 27 days of
use; re-verification on a page change and in a daily audit.

**Alternatives considered:**
1. Per-thread or per-conversation summaries (SeCom: topic units retrieve best, 71.57 against 53.87
   for summary memory).
2. Retrieval over raw wiki chunks at answer time (the responder stays tool-light and fast; workers
   already read pages).

**Reason:** A page is the wiki's natural topical unit, and a verified gist lets the voice answer general questions as recollection.

**Status:** pending Denis's review

---

## D-024 Consolidation tiers and maintenance model routing

**Date:** 2026-11-07

**Decision:** When the memory passes run and which models run them.

**Chosen option:** One `MaintenanceRunner` runs one job at a time: conversation-end jobs (sleep
ingest, lessons capture, character appraisal) first; a light tier every 5 minutes whenever work
waits (gists for heartbeat drafts and worker-read pages, lexicon curation); a long tier every 90
minutes (gist re-verification and concept deltas, episode reconciliation against task records,
fact dedup); a daily tier at 03:30 local (day summary, reflection, decay and archive, gist audit,
turn calibration, wiki harvest, taste duel, trait accumulation and export); a weekly tier on Sunday
05:00 (the character pass, its verify and probes). Sonnet writes, Haiku
checks, Opus takes one flagged item at a time, logged, per CLAUDE.md routing. The lessons weekly
pass, when built (phase 2b), runs on Sonnet with single-item Opus escalation; this supersedes the
Opus-high weekly pass of research/notes/personality.md B8.3.

**Alternatives considered:**
1. Conversation-end passes only (round 1); gists and corrections wait for the end of a conversation.
2. Separate timers per component, each opening its own transactions.

**Reason:** One scheduler keeps passes from overlapping inside the database lock and keeps the routing rule in one place.

**Status:** pending Denis's review

---

## D-025 The `remember` tool and the `note` kind

**Date:** 2026-11-07

**Decision:** How Jarvis saves something at once when Denis asks it to remember.

**Chosen option:** A responder tool `remember(statement, about)` writes a memory of kind `note`,
author `responder`, op `add` only, with the current user turn quoted verbatim by code, importance
0.9, kind weight 1.2, visible to recall at once. The conversation-end passes generalise it: the
sleep agent turns `fact`, `outcome` and `other` notes into facts; the lessons consolidator turns
`preference` and `correction` notes into explicit observations; each writes a `generalised_as`
link, after which recall shows the derived memory alone. The responder prompt says to call it and
reply in a few words.

**Alternatives considered:**
1. A write tool for the responder over every memory kind (breaks single ownership per kind).
2. Routing notes in the 5-minute light pass with Haiku (memory_v2.md Recommendation 3; the note is
   already recall-visible, so generalisation at conversation end loses nothing).

**Reason:** A verbatim, add-only note keeps the consolidators the sole writers of what they own.

**Status:** pending Denis's review

---

## D-026 Task state from records and a faithfulness check

**Date:** 2026-11-07

**Decision:** How memory states task status correctly after the "two tasks still open" episode.

**Chosen option:** Task state is a code-computed fact wherever it is used: the transcript renderer
marks task starts and delivered answers; the sleep pass receives a task records block, sets
`open_task_ids` by code, and runs a deterministic guard plus a Haiku sentence check (role
`verifier`) on the episode and every fact before the commit; the session prompt picks the previous
episode by `attrs.t_end` and renders its open tasks from live records; `[tasks]` is present in
every turn context with `[finished]` lines. The long pass reconciles active episodes against
`worker_tasks` once each, which corrects episode M-01ARZ3NDEKTSV4RRFFQ69G5FAV.

**Alternatives considered:**
1. A prompt rule alone ("trust the task records").
2. A transcript-only faithfulness check (the transcript itself says "still running").

**Reason:** The evidence that falsified the episode lived in `worker_tasks` and turn metadata, outside the pass's view.

**Status:** pending Denis's review

---

## D-027 Schema migration with a snapshot and reserved kinds

**Date:** 2026-11-07

**Decision:** How `data/jarvis.db` gains the round-2 kinds, columns and tables.

**Chosen option:** `PRAGMA user_version` versions the schema. At version 0 with existing tables, the
migrator first copies the database through the SQLite backup API to
`data/backups/jarvis-v1-<UTC>.db` and checks every table's row count in the copy, then rebuilds
`memories` with the widened kind CHECK by the SQLite rebuild procedure (rowids kept, counts
compared, foreign keys and FTS integrity checked), adds the new columns with `ALTER TABLE`, and sets
version 2; any mismatch rolls back and keeps the snapshot. The kind CHECK adds `gist` and `note`;
the character layer's seven tables (D-029) and the lexicon tables are part of version 2, created
with `CREATE TABLE IF NOT EXISTS` in wave 1, so later packages change no schema. Every row is kept.

**Alternatives considered:**
1. A fresh database for round 2 (loses Denis's conversations and memories).
2. Dropping the kind CHECK (removes the schema's guard on kinds).

**Reason:** SQLite cannot alter a CHECK in place, and the data is Denis's.

**Status:** pending Denis's review

---

## D-028 First-person wording of the growth section of `core.md`

**Date:** 2026-11-07

**Decision:** How `core.md` describes the parts of Jarvis that change, given that the responder
named "the sleep agent" and "the lessons consolidator" to Denis.

**Chosen option:** The section "Evolving parts (in the memory store, mine to edit by delta)" is
reworded in Jarvis's first-person voice, naming no internal component and no file path:
"## How I grow / My views, lessons and your preferences grow from our conversations; I remember
what matters after we talk, and I note things at once when you ask me to. My temperament, interests
and way of talking change slowly, through what I read and what we live through together, and the
commitments above stay as they are." The rest of `core.md` stays unchanged. WP21 makes the edit.

**Alternatives considered:**
1. Exclude the section from the responder prompt and keep the file as it is.
2. Delete the section.

**Reason:** The responder reads the whole sheet, and a first-person sentence tells it how to speak of its own memory.

**Status:** decided by the orchestrator under Denis's delegation

---

## D-029 Two-layer self-model: fixed constitution and evolving character

**Date:** 2026-11-07

**Decision:** How Jarvis's personality itself evolves, slowly, from reading and experience.

**Chosen option:** The design of research/notes/personality_v2.md (Ethos-2), docs/ARCHITECTURE.md
3.20. (a) A constitution that stays fixed: the `core.md` sections "What I am", "Commitments",
"Voice", "Boundaries" and "How I grow". (b) A character layer of at most 24 first-person traits in
eight families (character, taste in ideas, taste in writing, what it finds funny, which of its
humour lands, habits, relationship, interests), each with strength, stage, evidence and full
revision history, in tables written only by role `personality`. The analogue of emotion is an
appraisal: Claude's judgement of one experience against Jarvis's concerns in Scherer's checks, a
feeling word, an elegance judgement and its own sentence about what it likes, with intensity set by
code weights. Appraisals come from conversations (end tier), heartbeat reads with a prediction
graded against the page, worker results and daily taste duels. Code accumulates decayed pressure
and declares a candidate due only when pressure, appraisal count, distinct sessions and span all
pass the family's thresholds, so one conversation changes nothing; the weekly character pass
(Sonnet medium, one flagged item to Opus high) lets Claude decide, in its own words and with
reasons quoting the record, whether it recognises the pattern as its own taste, adopting at most 2
revisions and 1 new trait a week. Guards: social and epistemic channel locks, a held-out duel
consistency check, a Haiku verify against the constitution, a drift lexicon, a shadow version that
becomes active only after the 40-item probe gate, rollback by revision row, and the owner's
exported trait file whose edits outrank evolution. At first run the "Temperament" sentences of
`core.md` seed the traits. The session prompt is constitution, responder prompt, "Who I am now"
(at most 8 lines), self-model; each turn adds at most 2 scoped traits.

**Alternatives considered:**
1. A static `core.md` with only stances, lessons and preferences changing (round 1).
2. Free rewriting of `core.md` by a nightly pass (context collapse and identity drift:
   personality.md A1 [P4] [P5], memory.md ACE).

**Reason:** Denis wants a character that grows slowly from reading and experience above values that stay fixed.

**Status:** pending Denis's review

---

## D-030 Owner name as a setting

**Date:** 2026-11-07

**Decision:** How Jarvis knows whom it serves, so another person can install it.

**Chosen option:** `owner.name` (default `Denis`) in config. Prompts write `{owner}`, and one
`PromptLibrary` substitutes it by plain string replacement and writes rendered copies of the
path-passed prompts to `data/run/prompts/`; code strings read `config.owner.name`. The person id in
data stays `owner`, so a name change keeps every row. `core.md` stays the owner's own text.

**Alternatives considered:**
1. Keep "Denis" hardcoded (13 code strings, 39 prompt mentions).
2. Python `str.format` templating of prompts (breaks on the JSON braces in prompts).

**Reason:** One setting serves every owner, and plain replacement leaves prompt JSON intact.

**Status:** pending Denis's review

---

## D-031 Heartbeat presence with the camera off

**Date:** 2026-11-07

**Decision:** When the heartbeat treats the owner as present without a camera.

**Chosen option:** With no human state, the owner is present while the latest user turn, spoken or
typed, ended within `heartbeat.presence_window_min` (60) minutes; the present interval (20 minutes)
applies then, the absent interval (60 minutes) after. With a camera, the human state decides.

**Alternatives considered:**
1. Present while the last turn lies within `conversation_idle_s` (polish.md 3; never true at an
   admitted tick, since a tick waits for the conversation to end after 600 s).
2. Treat a missing camera as absent (the round-1 behaviour: 60-minute cadence for the whole stage).

**Reason:** Speaking or typing to Jarvis is the presence signal available without the camera.

**Status:** pending Denis's review

---

## D-032 Clause splitting for speech

**Date:** 2026-11-07

**Decision:** Where the clause splitter cuts a streamed reply for synthesis.

**Chosen option:** A comma closes a clause only in the first clause of a reply, once it holds 6
words, and only when the words on both sides of the comma are not both capitalised (`I` forms count
as lowercase); the comma decision waits for the next word; the 0.5 s deadline applies to the first
clause only; later clauses close at newlines and `. ! ? ; :`.

**Alternatives considered:**
1. Commas everywhere after 6 words (round 1; Pocket TTS turns each comma into a sentence end).
2. Sentence ends only (first audio waits for a whole first sentence).

**Reason:** The first clause carries the latency, and every later clause has the playback of the previous one to form.

**Status:** pending Denis's review

---

## D-033 Live partial transcript on one line

**Date:** 2026-11-07

**Decision:** How partial transcripts appear in the terminal.

**Chosen option:** The live partial is the first line of the prompt_toolkit prompt message above
`> `, redrawn in place by `invalidate()`, cut to one row, with a dim `…listening` cue while the turn
controller holds the floor; finals print above it through `patch_stdout`.

**Alternatives considered:**
1. ANSI cursor control over printed lines (`patch_stdout` escapes ESC and buffers to newline).
2. Partials in the bottom toolbar (shares the row with the status line).

**Reason:** The prompt message is redrawn by the same machinery the status line already uses.

**Status:** pending Denis's review

---

## D-034 (caps superseded by D-040) Round-2 SDK roles and daily budgets

**Date:** 2026-11-07

**Decision:** Which roles meter and cap the new Claude calls.

**Chosen option:** New roles `sleep_light` (Sonnet; light-tier gists and lexicon curation; 0.10 USD
per pass, 0.50 per day), `verifier` (Haiku; sentence checks and the weekly trait verify; 0.30 per
day), `personality` (Sonnet; appraisals, duels, the character pass, the probe judge, the portrait;
0.80 per day, personality_v2.md R6) and `probe` (Haiku; probe answers; 0.20 per day). `sleep_agent` rises to 1.20 per day for the conversation-end, long and daily tiers
(0.30, 0.40 and 0.60 per pass). Heartbeat stays at 0.05 per tick and 1.00 per day.

**Alternatives considered:**
1. Every maintenance call under `sleep_agent` with one larger cap (a busy light tier could starve the
   conversation-end ingest).
2. Probe answers under `responder` (uncapped role).

**Reason:** A cap per kind of work keeps one pass from spending another's budget.

**Status:** pending Denis's review

---

## D-035 Dependencies for round 2

**Date:** 2026-11-07

**Decision:** Which Python packages round 2 adds.

**Chosen option:** `uv add "rapidfuzz==3.14.6" "scikit-learn==1.9.1" "librosa==1.0.0"`. rapidfuzz
(MIT, C++ Levenshtein) is new for the lexicon matcher; scikit-learn and librosa are already locked
as transitive dependencies and become direct for the turn calibrator and the prosody meter. No
Homebrew change.

**Alternatives considered:**
1. Pure-Python Levenshtein (18 ms at 631 entries against a 5 ms budget).
2. jellyfish for phonetic keys (the prototype's own key is 30 lines and measured).

**Reason:** Compiled drop-ins where they exist, and nothing new beyond the matcher's need.

**Status:** pending Denis's review

---

## D-036 Reconciling the round-2 notes on maintenance scope

**Date:** 2026-11-07

**Decision:** Which light-tier duties of research/notes/memory_v2.md Recommendation 2 the light tier carries.

**Chosen option:** The light tier carries gists (heartbeat drafts and worker-read pages) and lexicon
curation, and runs whenever such work waits, in or out of a conversation. The conversation-end
ingest stays the only episode writer (no rolling provisional episode); note generalisation runs in
the conversation-end passes (D-025); task-state reconciliation runs in the long tier. Lexicon
curation moves from a conversation-end pass (lexicon.md 6.6 step 4) to the light tier. The TurnTick
bus event of the board is replaced by a `TurnController.view` property the UI reads.

**Alternatives considered:**
1. The full light-tier list of memory_v2.md (rolling episode, Haiku note routing, code task
   reconciliation every 5 minutes).
2. Lexicon curation inside the sleep agent's conversation-end transaction (lexicon.md, Mnemo-2's
   board answer).

**Reason:** Each duty sits in the one pass whose evidence it needs, with the fewest writers per table.

**Status:** pending Denis's review

---

## D-037 Brain-view terminal interface as the last round-2 package

**Date:** 2026-11-07

**Decision:** Where the new "computational brain" interface Denis asked for sits in round 2.

**Chosen option:** A view-only interface (agents, thinking, memory, personality, heartbeat, cost;
speaking and listening effects; the transcript as a selectable pane) replaces `src/jarvis/ui/` in
work package WP23, the last wave, after every event and store it reads exists. It reads the bus and
the stores and publishes only `UserTextSubmitted` and `StopRequested`, as the current UI does. Its
technology and any new event types follow research/notes/ui.md (Atelier); new event types join the
contracts before WP23 starts. WP18's in-place partial line ships first, so round 2 has a working
interface throughout.

**Alternatives considered:**
1. Build the brain view in wave 2 beside WP18 (the events it shows, from gists, lexicon and
   character passes, exist only after waves 2 and 3).
2. Extend the current prompt_toolkit status line with more segments.

**Reason:** A view over every component is built last, once the components it shows publish their events.

**Status:** pending Denis's review

---

## D-038 Interface object for the brain view

**Date:** 2026-11-07

**Decision:** Which computer-brain object the Plate-style main view draws.

**Chosen option:** `soc_die`: a system-on-chip seen from above like a die photo, its functional blocks named for Jarvis's functions with leader lines to margin captions (research/ui_mockups/round2/soc_die_idle.png is the reference).

**Alternatives considered:**
1. `chiplets`: nine chips on an interposer joined by engraved traces (the designer's first recommendation).
2. `package`: the chip in its package with bond wires to named pins.

**Reason:** Denis's favourite is the soc_die idle render.

**Status:** decided by Denis

---

## D-039 Rolling context window for the responder

**Date:** 2026-11-07

**Decision:** How a long conversation stays within the responder's context without a voice gap.

**Chosen option:** Auto-compaction is disabled for the responder (`DISABLE_AUTO_COMPACT=1`). A background handover opens the next session when the live session's measured context (input plus cached tokens of the last call) reaches 500,000 tokens, seeded with a summary of everything before the most recent 128,000 tokens plus those tokens verbatim, and swaps it in at a turn boundary; the cycle repeats. A forced handover fires at 800,000 tokens if the background one is late or fails. All three numbers are config values. A conversation after a 10-minute gap starts clean, without a summary of the previous one. Time to first word and cost per reply are measured at about 100k, 300k and 500k tokens before the defaults are final.

**Alternatives considered:**
1. Handover at 200,000 carrying 40,000 (the orchestrator's first choice, unmeasured): too little room for deep conversations.
2. The CLI's own auto-compaction at 967,000 tokens: it runs inside the live query and freezes the voice while it runs.

**Reason:** Denis's numbers; the 1M window is served for use, and deep conversations need room.

**Measured (research/notes/context_growth.md):** with the prompt cache warm, Haiku's first words arrive in 1.1 s at 156k, 1.4 s at 318k, 1.1 s at 454k and 2.0 s at 730k tokens; a cold first reply takes 3 to 13 s, so the handover primes the new session with one background query before the swap. Cost per warm reply rises from $0.008 at 156k to $0.023 at 454k.

**Status:** decided by Denis; confirmed by measurement

---

## D-040 Cost caps are runaway guards sized from measured costs

**Date:** 2026-11-07

**Decision:** How large the per-session `max_budget_usd` caps and the per-role daily caps are.

**Chosen option:** Every cap is a guard against a loop or a runaway session, and a normal session or a normal day stays far below it. A per-session cap is at least 10 times the highest measured normal cost of that session, rounded up to a round number, with a floor of $0.50 for every maintenance session; worker caps stay at or above their earlier values. A daily cap is at least 20 times a normal day of its role, counted as the sessions of a heavy normal day at the highest measured cost. Tool-call caps and repetition breakers stay as they are and remain the primary loop guard. Every cap is a named, positive config value: `workers.max_budget_usd` per effort ($5 / $10 / $20) and `workers.escalation_budget_usd` ($2), `heartbeat.max_budget_usd` ($1), `responder.summary_budget_usd` ($20), `sleep.ingest_budget_usd` ($0.50), `sleep.dedup_budget_usd`, `sleep.daily_budget_usd` and `sleep.gist_budget_usd` ($1 each), `sleep.check_budget_usd` ($0.50), `lessons.capture_budget_usd` and `lexicon.curate_budget_usd` ($0.50), the `character.*_budget_usd` caps (appraisal, duel, revision check and probe answer $0.50; probe judge and portrait $1; the weekly pass session $2), and `budget.daily_usd` (heartbeat $80, sleep_agent $50, sleep_light $40, lessons $5, verifier $10, personality $20, probe $2, worker $100, escalation $20).

**Measured basis (research/PROGRESS.md, research/notes/memory_v2.md, personality_v2.md, sdk_cost.md, `sdk_runs`):** worker low $0.09-0.43, medium $0.44, high $1.06; heartbeat tick $0.015-0.084; sleep ingest $0.010-0.021; lessons capture $0.007-0.014; appraisal $0.019; gist write about $0.045; sentence check $0.001-0.004; probe answer about $0.0003. Unmeasured sessions take $1 for a single query at effort medium or with a large input, and $2 for multi-query sessions and Opus escalations. The handover summary is sized from its input: about 372,000 tokens at the measured cold Sonnet rate of about $4.25 per million tokens (sdk_cost.md run 02) is about $1.60 per handover, and one handover counts in the sleep_agent normal day. `tests/config/test_jarvis_config.py` holds both tables and checks every cap against them.

**Alternatives considered:**
1. The earlier tight caps (a $0.05 gist cap against a $0.045 write, a $0.05 heartbeat cap against a $0.084 tick).
2. No caps at all.

**Reason:** Claude usage is part of Denis's subscription; the caps exist to stop loops and runaway sessions, and a cap a normal session reaches cuts real work off mid-write.

**Status:** decided by Denis

---

## D-041 Terminal interface library

**Date:** 2026-11-07

**Decision:** Which library draws the clickable brain view.

**Chosen option:** Textual 8.2.8 (Python 3.9 to 3.14), measured by Atelier at 1.2 % of one core idle and 9 to 13 % with every effect at 15 fps, worst loop delay 7.7 ms (research/notes/ui.md).

**Alternatives considered:**
1. prompt_toolkit full-screen layout (the current UI library; no CSS layout or widget set).
2. Rich Live panels (no mouse input).

**Reason:** Mouse, layout, widgets, timers and headless rendering in one library at a measured cost that leaves the audio loop untouched.

**Status:** decided by the orchestrator (dependency added with uv)

---

## D-042 Mind and voice

**Date:** 2026-11-07

**Decision:** Which model holds the conversation and how fast speech coexists with deep reasoning.

**Chosen option:** Opus at medium effort is the conversational mind and holds the conversation history, with its thinking streamed as summaries. It launches workers through its tools with effort low, medium or high chosen per task. Haiku narrates Opus's thinking in short spoken asides while Opus thinks, falls silent when the answer starts, and stays quiet on turns without thinking. Where it works with one shared history, a quick lane lets Haiku answer greetings and short social turns directly; otherwise every turn goes to Opus. The System 1 decision port waits; today's rules stay.

**Alternatives considered:**
1. Haiku as the conversational mind with Opus only in workers (the round 1 and 2 design).
2. Per-turn effort switching in one Opus session through a private CLI control request (fragile across CLI updates).

**Reason:** Denis wants the mind he reasons with to have Opus's intelligence and Haiku's fluency in speech (research/notes/mind_voice.md).

**Status:** decided by Denis

---

## D-043 Scope of the startup write guard

**Date:** 2026-11-07

**Decision:** Which locations the startup guard walks for planted symlinks and hard links.

**Chosen option:** The guard walks Jarvis's own data and models directories for inner links that leave them, and checks every other write location (the Claude CLI's configuration directory and ~/.claude.json, the Hugging Face hub and xet caches, the Pocket TTS cache) as a location that must neither lie inside the wiki nor contain it. Worker and heartbeat sessions run with the wiki as working directory and read-only tools; independent verifiers confirmed by test that they write no file there.

**Alternatives considered:**
1. Walk the Claude CLI's directory and the model caches for inner links too (the owner's own directories, large, outside Jarvis's files).
2. Run worker and heartbeat sessions from a working directory outside the wiki (their reads already resolve through the confinement roots).

**Reason:** Jarvis guards its own files; the owner's tool directories are checked as locations.

**Status:** decided by the orchestrator

---

## D-044 Generic character text, deployment from config

**Date:** 2026-11-07

**Decision:** Where Jarvis's knowledge of its deployment (the research wiki) lives.

**Chosen option:** The character sheet stays generic. Its "What I am" section reads: "A research companion: an artificial intelligence whose mind is a Claude model, living on this computer. I hear, speak and remember here, on this machine. I read the web and the folder I was given, and I never change what I read there. My character grows slowly from what I read and live through. My memory keeps what matters from our conversations and my reading, and between conversations I keep reading and thinking on my own." A config-generated "Where I live" section in the session prompt states what the folder holds; prompts speak of "the folder" generically.

**Alternatives considered:**
1. The wiki named in the character sheet (the round 1 text).
2. "Super intelligence" in the self-description (risks Jarvis overclaiming about itself).

**Reason:** Jarvis grows beyond one wiki; the deployment changes, the character stays.

**Status:** decided by Denis

---

## D-045 Remember as a marker resolved in context

**Date:** 2026-11-07

**Decision:** What "please remember that..." stores.

**Chosen option:** The responder records a marker (the owner's words, turn and conversation) visible only inside its own conversation; the end-of-conversation pass resolves it against the transcript, task records and related memories into a fact that names its referent and links to the related memory, a correction that supersedes an existing memory, a preference routed to the lessons pass, or an unresolved question; the marker is then linked as resolved.

**Alternatives considered:**
1. Save the statement immediately as a retrievable note.
2. Store nothing and rely on the transcript alone.

**Reason:** Denis: a floating "Moreau is the main author" fills memory with sentences that relate to nothing.

**Status:** decided by Denis

---

## D-046 Read-back before commit in every store

**Date:** 2026-11-07

**Decision:** How memory writes are verified.

**Chosen option:** Every write in MemoryRepository, LexiconStore, PersonalityStore and TurnLog reads back every column it wrote inside the same transaction before commit and raises LostWriteError on a missing or altered row; updates aimed at missing rows raise ValueError.

**Alternatives considered:**
1. Read-back in MemoryRepository.apply only.
2. Trust SQLite's transaction result.

**Reason:** Independent verifiers reproduced silent lost writes in the round 2 tables.

**Status:** decided by the orchestrator

---

## D-047 Relevance floor for past conversations

**Date:** 2026-11-07

**Decision:** How earlier conversations reach a new one.

**Chosen option:** Episodes, facts, standing opinions and undelivered worker results from earlier conversations enter a turn only above a cosine relevance floor (config value, starting at 0.68); the finished-task window covers the current conversation; a new conversation carries no summary of the previous one.

**Alternatives considered:**
1. Inject the previous conversation's summary into every new session.
2. Recall by recency without a floor.

**Reason:** Denis: a new conversation is new; past ones return only when the topic calls for them.

**Status:** decided by Denis
