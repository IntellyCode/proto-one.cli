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

**Status:** superseded by D-085; System 1 words every answer from the worker's full result.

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

**Status:** superseded by D-436 (Voice Processing I/O on `AVAudioEngine`).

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

**Chosen option:** Opus at medium effort is the conversational mind and holds the conversation history, with its thinking streamed as summaries. It launches workers through its tools with effort low, medium or high chosen per task. Haiku narrates Opus's thinking in short spoken asides while Opus thinks, falls silent when the answer starts, and stays quiet on turns without thinking. A quick lane lets Haiku speak the first line of greetings and short social turns at once; the mind reads every turn, adds nothing when the line is the whole reply, calls a tool when the turn needs an action, and speaks the rest after it. The System 1 decision port waits; today's rules stay.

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

---

## D-048 One listening gate, awake by name

**Date:** 2026-11-08

**Decision:** Where the microphone's listening state lives and how it closes and opens.

**Chosen option:** One `Listening` object holds the gate and its reason. It closes `listen.idle_s` seconds after the last user turn's end, at the owner's M key, or at the assistant record of a reply that called the `mute` tool; the idle close waits for the reply record while a lane plays. The microphone keeps running while the gate is closed: blocks pass Silero and the `wake_window_s` ring of `UtteranceBuffer`, the shared Parakeet stream feeds `NameGate`, and a phonetic hit reopens one utterance from the start of the sentence carrying the name and publishes `NameHeard`. That sentence becomes the first turn. Half-duplex gating keeps priority over the wake path. Text mode keeps its typed-only path.

**Alternatives considered:**
1. Stop the microphone and the transcriber while muted.
2. Keep the typed-only mute flag in `SpeechInput` and the display copy in the interface.

**Reason:** The design contract in `research/notes/design_sentinel.md`; the owner's name is the one way back without a key.

**Status:** decided by the orchestrator

---

## D-049 The muted path transcribes speech segments with Parakeet

**Date:** 2026-11-08

**Decision:** Which name-spotting path runs while the listening gate is closed, and its measured cost.

**Chosen option:** Silero VAD segments the muted microphone, each segment runs through the shared streaming Parakeet instance, and its partials feed `NameGate`; the transcriber feeds while the segment is speaking. Measured on this M1 Pro with real Parakeet on recorded 10 s speech: 48.8 % of one core on nearly continuous speech (9.65 s speech, 2 segments, 0.37 % VAD, 0.21 generations per speech second), 57.4 % for a single generation over the same sample, and 31.6 % on pause-rich audio (7.82 s speech, 3 segments, 0.36 % VAD, 0.38 generations per speech second). The path ships because it reuses the loaded Parakeet instance, adds no weights, and delivers the name as a partial in about 1.0 s, which the sentence-trim path in D-048 is built around.

**Alternatives considered:**
1. Two-stage keyword spotter: an openWakeWord-class KWS always on at about 2-5 % of one core, followed by one Parakeet batch pass over 3 s around a hit to confirm and trim the sentence. The cost falls to a few percent; the accuracy ceiling becomes KWS recall on the owner's voice and on video audio, which is unmeasured, and the false-accept threshold asks for tuning.
2. Feed the whole muted stream through Parakeet continuously: 56.4-57.4 % of one core on the measured samples, the costliest form.

**Reason:** The owner's condition that the muted path transcribes speech alone; the segment-gated Parakeet path keeps the cost at roughly half a core on continuous speech and a third on pause-rich audio, and it ships this cycle with the loaded model. The keyword spotter waits for measured recall and false accepts, recorded as item 26 of `docs/BACKLOG.md`.

**Status:** decided by the orchestrator

---

## D-050 Quiet hours run from 22:00 to 06:00

**Date:** 2026-11-08

**Decision:** The default quiet window in which the heartbeat holds every tick.

**Chosen option:** `quiet_start: "22:00"` and `quiet_end: "06:00"` in `config/jarvis.yaml`, with the config test and the admission-policy test following.

**Reason:** Denis set the window for this cycle.

**Status:** decided by Denis

---

## D-051 An owner's repeat activates a lexicon alias at once

**Date:** 2026-11-08

**Decision:** The evidence an alias needs before it corrects speech.

**Chosen option:** A correction the owner repeats in the same conversation activates the alias immediately; a typed spelling after a mishearing counts as `owner_corrected` and activates it as well; every other path keeps `accept_conversations` two, and three for a phrase made only of ordinary words.

**Alternatives considered:**
1. Keep the two-conversation floor for every signal: two Knightian candidates have one conversation each, which is why the dictionary held six aliases after several corrections.

**Reason:** Denis's corrections are the authority on his own vocabulary, and the previous evidence floor kept them out. `research/notes/design_gloss.md` records the thresholds and the tests.

**Status:** decided by the orchestrator

---

## D-052 A fixed connection-trouble line

**Date:** 2026-11-08

**Decision:** How Jarvis tells the owner that a turn reached no model because the network is the failure.

**Chosen option:** `voice.connection_line` holds a list of short lines chosen in rotation. When every attempt at one answer sentence meets a connection, timeout or API failure, the voice speaks the next line, ends that answer, records the sentence as unspoken and returns to `idle`. The line is config text because generation needs a reachable model; the usage pause line is the same kind of emergency fallback. When the Opus mind loses its connection before its answer, `CommitSequence` speaks the next line through speech output, records the user turn, records the assistant turn as failed and returns to `idle`. The spoken line reaches the interface through the speech output and the transcript.

**Alternatives considered:**
1. Reuse the lost-thread line: it needs a working bridge query, which a network failure refuses.
2. Wait in silence and retry on the next turn: the owner hears silence and learns the cause only when the next turn succeeds.

**Reason:** One short line names the failure at once, and the next turn starts a fresh query.

**Status:** decided by the orchestrator

---

## D-053 The voice session cap is a runaway guard sized from its measured cost

**Date:** 2026-11-08

**Decision:** How large `voice.max_budget_usd` and `voice.summary_budget_usd` are.

**Chosen option:** A ten-query voice session is measured at $0.001367 on this machine; one handover summary is estimated at $0.021523. `voice.max_budget_usd` is $2.00, about 1,460 times the measured session cost, and `voice.summary_budget_usd` is $2.00, about 93 times the summary estimate, each at least ten times per D-040. When a query ends at the session cap, the voice hands over at once and the sentence retries on the new session.

**Measured basis:** Ten text-mode queries in one `voice` session (role `voice`, model `haiku`, effort `low`, job `voice-measure-1794151041`) through the real gateway on this machine on 2026-11-08, with `ANTHROPIC_MODEL`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL` and `ANTHROPIC_DEFAULT_HAIKU_MODEL` removed from the shell. The ten runs sum to $0.001367 in `sdk_runs` in a scratch database, and the session context grows from 2,082 to 3,367 tokens. Role `voice` in `data/jarvis.db` holds zero rows, so the earlier $0.042496 figure has no row in its cited store. The handover-summary figure $0.021523 is an estimate; `data/jarvis.db` holds zero `voice_summary` rows.

**Alternatives considered:**
1. A cap close to the measured cost: a normal session reaches it and cuts the voice off mid-reply.
2. No cap: a loop spends without bound.

**Reason:** The cap is a runaway guard per D-040; a ten-query session uses about a fifteen-hundredth of it.

**Status:** decided by the orchestrator

---

## D-054 Task status rendered live from the task records

**Date:** 2026-11-08

**Decision:** How stored episodes and the turn context carry the status of a background task.

**Chosen option:** Stored episodes carry no task-status sentence; the `sleep_ingest` prompt states
the rule. The context assembler renders the current status of each task named by a recalled
episode in the `[finished]` section, read from `worker_tasks` and deduplicated against this
conversation's tasks finished in the last 24 hours; queued and running tasks stay in `[tasks]`.
`EpisodeReconciler` and `TaskStateGuard` are removed. Existing episodes holding a task-state claim
get a one-time cleanup on the first sleep pass after a start, keyed
`maintenance.task_state_cleaned`: `MemoryRepository.strip_task_state` supersedes an episode whose
sentence names a task beside an open-state phrase, keeps its other sentences, and archives an
episode left with no sentence. The cleanup runs through the repository's normal write path, so the
successor is embedded and indexed with its text.

**Alternatives considered:**
1. A schema migration: another version bump and rebuild of `memories` for a text-only edit.
2. The stored text alone: an episode recalled months later still states the status it had then.

**Reason:** The live render reads the records at assembly time, so every recalled episode shows the
current status; the cleanup removes the claim class that produced the day-one episode.

**Status:** decided by the orchestrator

---

## D-055 The mind's sentence units set the spoken clause

**Date:** 2026-11-08

**Decision:** Which of `ClauseSplitter`'s guarantees carry over to the code that streams and
voices an answer.

**Chosen option:** `Sentences` (`src/jarvis/brain/sentences.py`) closes the mind's stream into
`AnswerUnit`s at `. ! ?` past a closing quote or bracket and at a newline, keeping the
abbreviations in `ABBREVIATIONS` and decimals such as "3.2" inside their unit. A comma stays
inside its unit, so titles, lists of capitalised names and later clauses keep their commas.
`VoiceSession` words each `AnswerUnit` whole, and `_markdown` and `_clean` strip markdown and
humour tags from that reply.

These assertions of the deleted `tests/speech/test_clause_splitter.py` are retired with the
splitter: `test_first_clause_closes_at_comma_once_it_has_six_words` (the six-word first comma),
`test_pronoun_i_after_a_comma_counts_as_lowercase` (the `I` exception in the capitalisation
test), `test_comma_decision_waits_for_the_next_word` (buffering until the word after a comma),
`test_deadline_closes_open_clause_after_last_complete_word` and
`test_deadline_is_silent_after_the_first_clause` (the first-clause deadline). The `;` and `:`
clause ends in `test_closes_at_sentence_punctuation`, the per-line decomposition in
`test_strips_markdown`, and `test_a_streamed_written_answer_reaches_speech_as_prose` are retired
as well.

**Alternatives considered:**
1. Keep the splitter in front of the voice: it splits sentences the mind has already closed and
   pays a comma rule and a deadline for pacing the voice draws from the unit boundary.
2. Cut each `AnswerUnit` at its first comma once it reaches six words: the unit is one complete
   sentence, and its commas belong inside it.

**Reason:** Opus closes an answer into sentences, `AnswerUnit` carries one sentence, and the
voice words it whole, so the unit boundary sets the pace; a splitter composing clauses from a
token stream has no work in that pipeline.

**Status:** decided by the orchestrator

---

## D-056 Every memory records its source, and background reading ranks lower in recall

**Date:** 2026-11-08

**Decision:** How recall separates the owner's memories from rows Jarvis derived from its own reading.

**Chosen option:** Every memory written through `MemoryRepository.apply` carries `attrs.source`, one of `owner`, `conversation`, `heartbeat`, `worker` or `reflection`. The writers set it where the content enters memory: responder remember markers and lessons rows are `owner`; sleep facts, stances, episodes and marker resolutions are `conversation`, with a fact or stance that cites a delivered worker turn marked `worker` and one that cites an `H-` finding marked `heartbeat`; gists take `worker` or `heartbeat` from their origin; an escalation answer is `reflection`. An older row whose attrs hold no source counts as `conversation`. Recall multiplies `kind_weight` by `source_weight` from config, 1.0 for `owner` and `conversation` and 0.7 for `heartbeat`, `worker` and `reflection`; `recall_deep` ignores the source factor. A heartbeat row that a conversation update supersedes takes the new row's `conversation` source.

**Alternatives considered:**
1. Weight by kind alone: repetitive heartbeat and wiki vocabulary crowds the owner's facts out of recall.
2. Keep gists in the weighted pool: they already have their own slot, so the factor stays outside `Retriever.gists`.

**Reason:** `research/notes/agent_harnesses.md` recommendation 5 and Hermes Agent's recall blindness. The ranking test is in `tests/memory/test_retriever.py`; the logged-query comparison over `data/jarvis.db` reports 34 of 98 queries with a changed top-8 and background rows falling from 34 to 1 across those slots.

**Status:** decided by the orchestrator

---

## D-057 Memories from background sources pass an injection scan at write time

**Date:** 2026-11-08

**Decision:** How text that reaches memory from a worker result, the heartbeat or a reflection is checked against prompt injection.

**Chosen option:** `memory.injection_scan` holds `enabled`, `untrusted_sources` (`heartbeat`, `worker`, `reflection`) and the regular expressions of five categories: `instruction`, `impersonation`, `exfiltration`, `tool_call` and `data_link`. `MemoryRepository.apply` runs the scanner over every inserted or updated memory whose resolved source is untrusted. A match stores the row with `attrs.flagged = {category, pattern}` and logs a WARNING; the row stays in the table and `recall_deep` returns it. Recall, `Retriever.gists` and `SelfModel` leave out a flagged row and a stance whose `evidence_refs` names one. Memories from `owner` and `conversation` sources are stored as written.

**Alternatives considered:**
1. Delete a matching row: a wiki page that quotes an injection as research content stays available to an explicit search.
2. Scan every memory: the owner's own words and the conversation form the trusted source, and their text passes untouched.
3. A classifier: the configured patterns cover the five categories now; `research/notes/agent_harnesses.md` recommendation 10 leaves classification to a later phase.

**Reason:** `research/repos/hermes-agent/tools/memory_tool_store.py` and `threat_patterns.py`. The scan over the 29 existing memories whose inferred source is untrusted reports 0 hits.

**Status:** decided by the orchestrator

---

## D-058 One vocabulary, and the mind reads what the voice said aloud

**Date:** 2026-11-08

**Decision:** How the prompts name Jarvis's parts, and how the mind learns what the voice spoke.

**Chosen option:** `config/prompts/glossary.md` defines one term per component: the mind, the voice, the first line, an aside, the answer, what was said, the owner, a task and memory. `PromptLibrary` prepends the definitions of the terms each prompt uses and raises `ValueError` when a prompt uses a term the glossary lacks. Prompt text and per-turn labels carry these terms: `[spoken]` labels the clauses already spoken in the voice prompts and history, and the per-turn prefix reads "The first line, as the voice spoke it:". Each mind turn opens with a `[spoken]` section holding the previous assistant turn's `bridge_text` and `text`, in spoken order, then the owner's words, then "If the voice changed your meaning, say so and correct it in your reply." The assistant turn keeps the voice's words in `text` and the mind's sentences in `raw_text`. `voice.spoken_record_enabled` turns the section on, and `voice.spoken_record_tokens` caps it with the oldest sentences dropped first.

**Alternatives considered:**
1. A new turn column for the mind's text: `raw_text` holds it for assistant turns, and the turn schema stays unchanged.
2. Per-sentence storage of the spoken record: `text` already holds the asides and answer sentences in spoken order, with the first line in `bridge_text`.
3. A separate query to summarise the spoken turn: the record renders from stored records with no model call.

**Reason:** `docs/FIDELITY.md` items 0 and 1; `research/notes/think_while_talking.md` recommendation 6 keeps the spoken log as shared history, and RelayS2S shows continuation from committed spoken text retains 99 % of answer quality. Tests cover the barge-in fraction, a rejected aside, a social turn, the first turn, a handover, a connection line, the token cap and the flag.

**Amendment 2026-11-08:** The record aggregates every assistant turn of the conversation in spoken order, oldest first, with the owner's current words after it. `voice.spoken_record_tokens` leaves the config. The one-turn case keeps the previous-turn shape.

**Status:** decided by the orchestrator

---

## D-059 Memory links leave the repository

**Date:** 2026-11-08

**Decision:** Whether the `links` table feeds recall or leaves the repository.

**Chosen option:** the table goes. `schema.sql` creates no `links` table; `MemoryRepository.link`, `PassScope.link`, the marker `resolved_as` and `relates_to` writes, the lessons `generalised_as` and `supports` writes, the recall traversal and the daily decay go with it. A marker's outcome stays in its `sleep_log` row, and an observation carries `matches_rule_id` and `relation` in its attrs.

**Alternatives considered:**
1. Read links in recall and decay weights daily. On the 98 logged user queries the stored table holds 0 rows and appends nothing. Two graphs induced for this decision from the 84 memories in `data/jarvis.db` give its best case: cosine-neighbour edges (188 links) append 262 items, 18 at cosine 0.68 or more, mean cosine 0.5761 against 0.5864 for the next-ranked unlinked items; subject, topic and evidence relations read from memory attrs (63 links) append 32 items, none at the cutoff, mean 0.5765 against 0.5720. The graphs come from an ad-hoc construction over the stored rows; the codebase writes zero `links` rows.
2. Keep the table with no reader: the writes and their read-back then buy nothing.

**Reason:** `docs/FIDELITY.md` item 4 gates the table on a measured gain. `research/notes/memory.md` 3.4 appends one-hop neighbours and 3.5 step 7 scales weights by 0.9 and drops those under 0.05, and A-MEM (arXiv 2502.12110) reports temporal F1 45.85 against 18.41; on this data the appended set sits at or below the next-ranked unlinked items. The table reopens on a measurement over logged queries once a writer in the ingest path fills `links` during a replay of the logged conversations, so the table holds the link set the pipeline retrieves; the comparison counts appended items, their cosine against `past_min_cosine` 0.68, and the token cost.

**Status:** decided by the orchestrator

---

## D-060 Every turn reaches the mind

**Date:** 2026-11-08

**Decision:** Whether a social line ends the turn or the mind reads the turn after it.

**Chosen option:** Every turn reaches the mind. The bridge's line still plays at once for greetings and small talk; the mind reads the turn with the line as already said and returns an empty answer when the line is the whole reply, calls the tool when the turn needs an action, and otherwise speaks the rest after the line. An empty answer leaves the line as the assistant turn's whole text; an answer keeps the line apart as `bridge_text`. The mind receives the turn as "The first line, as the voice spoke it: <line>. Continue from it."

**Alternatives considered:**
1. The social line ends the turn: Haiku answers the greeting alone and the mind stays silent, so a social remark that needs a tool cannot act.
2. Route social remarks to the mind lane with no line: the greeting waits for the mind's first sentence.

**Reason:** Only the mind acts, so a turn it never reads cannot mute, remember or start a task. The line keeps the one-second greeting, and the empty answer keeps a greeting to one utterance.

**Amendment 2026-11-08:** The mind starts at commit, beside the bridge take, so its answer forms while the line is being prepared. The same-turn first line stays out of the mind's prompt; the mind reads the owner's words, and the voice receives the line and the mind's sentences and reconciles them, starting from the new part when the first sentence restates the line. The previous turn's spoken record stays in the context unchanged. A plain greeting returns an empty answer and leaves the line as the whole reply; a greeting that genuinely invites a question may ask one.

**Status:** decided by the orchestrator

---

## D-061 The turn path carries no prefetched line

**Date:** 2026-11-08

**Decision:** The shape of a turn after the mind starts at commit: whether a prefetched first line stays in the path, where the first speech comes from, and whether the responder session warms at startup.

**Chosen option:** The bridge leaves the turn path. `BridgeGenerator`, `BridgeFeed`, `PrefetchPolicy`, the floor line, the bridge validator, the `bridge` prompt and role, and the `bridge` config block are deleted; `CommitSequence` enters `answer_speaking` at commit and starts the mind while the final transcript pass runs. The mind reads the owner's words alone. The voice phrases the first thinking excerpt as soon as it holds the validator's `min_words` (2), with no `excerpt_words` minimum and no `aside_gap_s` wait; that phrase is the turn's first sound as soon as the voice call returns, and the answer clauses follow. Later asides keep the existing spacing, cap and wait request. A plain greeting returns no text, so the only speech is the thinking phrase when one exists. `responder.warm_at_start` sends one minimal query when the first responder session opens and logs its cost.

**Measured on 2026-11-08, text harness, model variables removed from the shell:**

| Turn | Commit | First excerpt arrived | First phrase played | First answer clause |
|---|---|---|---|---|
| Greeting | 17:42:07.56 | 17:42:13.29 (5.73 s) | 17:42:15.77 (8.21 s) | 17:42:18.18 (10.62 s) |
| Short question | 17:42:24.99 | none before the answer | 17:42:28.37 (3.38 s), the answer | same clause |
| Wiki question | 17:42:32.43 | 17:42:36.39 (3.96 s) | 17:42:37.49 (5.06 s) | 17:42:43.73 (11.30 s) |
| Task request | 17:42:50.73 | none before the answer | 17:43:05.57 (14.84 s), the answer | same clause |

The remaining floor is the mind's summary arrival plus the voice call: the wiki question's excerpt arrived 3.96 s after commit and the phrase played 1.10 s later; the greeting's excerpt arrived 5.73 s after commit and the phrase played 2.48 s later. On the short question and the task request the thinking yielded no excerpt before the answer, so the answer was the first sound. One short question, same harness: first-turn latency 3.59 s with the warm-up and 4.04 s without. Warm-up cost $0.0036 in that run and $0.0340 in the four-turn run, each logged on its own line. No clause repeated the first sound.

**Reason:** Every turn reaches the mind, so a prefetched line buys a fixed phrase at the cost of a second model call and a line the mind must avoid repeating. The first thinking phrase opens the turn as soon as the thinking exists; the remaining delay is the summary's own arrival and the voice call. The warm-up moves the system-prompt cache write before the first turn.

**Status:** decided by the orchestrator

---

## D-062 The Sonnet mind, the generated opening line and the full spoken record

**Date:** 2026-11-08

**Decision:** Which model serves the mind, where a turn's first sound comes from, and what the mind reads of what Jarvis said aloud.

**Chosen option:** The responder role runs Sonnet at high effort. Opus stays on the worker and escalation roles, and deeper thinking is reached through those subagents; teaching the mind to reach for them more readily is future work. At commit the voice asks for one short opening line from the owner's heard words alone, with the current style and the lines it said recently, and the line plays on the bridge lane as the turn's first sound. An empty reply or a failed query leaves the turn to the thinking and the answer. Asides keep the existing spacing, cap and wait request, and the first aside follows the opening line. The mind's `[spoken]` context aggregates every assistant turn of the conversation in spoken order, oldest first, with the owner's current words after it. `voice.spoken_record_enabled` switches the section, and `voice.spoken_record_tokens` leaves the config.

**Measured on 2026-11-08, four spoken turns through the real Sonnet mind and Haiku voice on a scratch data directory, model variables removed from the shell:**

| Turn | Commit | First sound | First aside | First answer clause |
|---|---|---|---|---|
| Greeting | 18:00:17 | 1.26 s | none | 2.65 s |
| Short question | 18:00:22 | 0.95 s | none | 4.02 s |
| Hard question | 18:00:35 | 1.23 s | 4.38 s | 6.94 s |
| Follow-up | 18:00:53 | 0.85 s | 4.10 s | 6.00 s |

The mind was served by Sonnet and the voice by Haiku, in 52 voice and responder queries and 53 model turns. First sound landed at 0.85 to 1.26 s, inside the old line's 0.6 to 1.9 s and well ahead of the thinking-first path's 3.4 to 14.8 s. The query count exceeded the 16-call budget for the measurement because the harness ran every answer clause of each turn.

**Alternatives considered:**
1. Opus as the mind: its first token measures 2.8 to 4.3 s against Sonnet's 0.8 to 1.3 s, and the opening line already carries the first sound.
2. A phrase list for the opening line: every word Jarvis speaks is generated.
3. A token-capped spoken record: the mind's handover bounds its own context, and the full record keeps the mind's picture aligned with what the owner heard.

**Reason:** `docs/FIDELITY.md` items 0 and 1, and `research/notes/think_while_talking.md` recommendations 1, 2 and 6. Sonnet reaches its first token earlier than Opus while the Opus workers keep the deep work. The opening line moves the first sound to commit, and the asides follow from the thinking. The full spoken record lets the mind correct a wording the owner heard and continue from it. The one-turn case keeps the previous-turn shape.

**Status:** decided by the orchestrator

## D-063 The Homebrew rubberband CLI as the time-stretch measurement tool

**Date:** 2026-11-10

**Decision:** Which tool measures time-stretch quality and cost for measurement E9 of `docs/PLAN_ROUND3.md at commit 8580c10`.

**Chosen option:** The Homebrew `rubberband` command-line tool, version 4.0.0 (`rubberband --version`), installed at `/opt/homebrew/bin/rubberband`, runs the R2 (`--fast`) and R3 (`--fine`) engines on 24 kHz mono WAV clauses at factors 0.85, 0.92, 1.08 and 1.15. `tools/delivery_samples.py` calls it as a subprocess on files in the session scratchpad. The tool serves measurement only; the Jarvis source tree, `pyproject.toml` and `uv.lock` carry no dependency on it. Denis approved the run on 2026-11-10. The adoption of a stretch engine in `PocketTtsEngine` follows the E9 numbers and is a separate decision.

**Reason:** `research/notes/expressive_tts.md` section 3 and open item M3.

**Status:** pending Denis's review

## D-064 sherpa-onnx and the CAM++ voiceprint model

**Date:** 2026-11-10

**Decision:** Which runtime and weights produce speaker embeddings for `SpeakerEmbedderPort`.

**Chosen option:** `sherpa-onnx` 2.0.1 (with `sherpa-onnx-core` 2.0.1, cp313 macOS arm64 wheel, Apache-2.0 as published on PyPI), added through `uv add`. The model is `3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx` (29,596,978 bytes, 512-value embedding), downloaded from `https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx` into `models/` by `jarvis fetch-models speaker`. The release page states "Each model has its own license"; the 3D-Speaker repository (`modelscope/3D-Speaker`) publishes its code under Apache-2.0 and states no separate weight licence. `src/jarvis/people/speaker_embedder.py` wraps the extractor. Denis approved the install and download on 2026-11-10.

**Reason:** `research/notes/speaker_identity.md` recommendation and measurement E3 of `docs/PLAN_ROUND3.md at commit 8580c10`; numbers in `research/notes/speaker_embedder_e3.md`.

**Status:** pending Denis's review

## D-065 The paradigm and the nothing token decide address

**Date:** 2026-11-10

**Decision:** How Jarvis decides whether speech is meant for it, and how every prompt is shaped.

**Chosen option:** Every prompt follows `config/prompts/PARADIGM.md`: lines of the shape `[tag]: text`, human speech named by its speaker (`[Person: Denis]`, `[Guest 1]`), signal tags for what the parts of Jarvis tell each other, rendered and parsed through `Signals`. Every final transcript reaches both the voice and the mind. The mind takes the speech as possibly addressed to Jarvis and replies `<|nothing|>` alone when the speech is meant for someone else; the voice replies `<|nothing|>` for a first line that stays unsaid, which leaves the turn to the mind. A turn whose first line and answer are both `<|nothing|>` ends unspoken. The mind mutes itself with `mute` when the room talks among itself. Code supplies timing, identity bands and `[Context]` lines as evidence.

**Basis:** Denis's resolution of F7 and F8 on 2026-11-10. A language model deciding address by itself scores near chance on a multi-party benchmark (`research/notes/people.md` 2.8), so measurement E12 labels 50 multi-person turns for the precision and recall of the nothing token; the live runs of waves 2 and 3 show a named turn and a silent turn between two speakers.

**Status:** decided by Denis; E12 pending

## D-066 Sonnet as the mind

**Date:** 2026-11-10

**Decision:** Which model serves the mind in round 3, and where output length comes from.

**Chosen option:** The responder role stays on Sonnet at effort `high` (D-062). The opening line's length and the answer's length are learned style: a rule such as "be briefer" reaches the mind through tier 1 of the memory tiers after consolidation, and code applies no length limit to what the mind returns.

**Basis:** Denis's resolution of F1 on 2026-11-10; first-token times of 0.8 to 1.3 s on Sonnet against 2.8 to 4.3 s on Opus (D-062).

**Status:** decided by Denis

## D-067 Model output reaches the speaker whole and prompts state positive rules

**Date:** 2026-11-10

**Decision:** Where behaviour of the voice and the mind comes from.

**Chosen option:** Code keeps every line a model returns. `ReplyReader` is the one reader of a reply: it recognises `<|nothing|>`, removes markdown, reads humour tags and ends unfinished text with a full stop. The aside validator, the opener-length instruction, `voice.max_words` and the word caps leave. Behaviour is shaped by prompting: every rule of every prompt is a positive statement of what to do (an aside names what the mind is weighing, in the mind's own words, and leaves the numbers, names and conclusions to the answer). `tests/personality/test_prompt_phrasing.py` scans `config/prompts/` for negated rule phrasing and lists each reviewed exception. Every cap, count and size bound on model input or output is a runaway guard sized at ten times or more the measured use (D-040); `max_asides` (30) and `excerpt_chars` (2500) follow that rule.

**Basis:** Denis, 2026-11-10 ("we never limit LLM output"; "we only add positive rules"), recorded in `.claude/memory/feedback-positive-prompts.md` and `.claude/memory/feedback-caps-are-guards.md`.

**Status:** decided by Denis

## D-068 The wake reads punctuation only

**Date:** 2026-11-10

**Decision:** How a muted Jarvis wakes on its name.

**Chosen option:** While the gate is closed, `NameGate` wakes on the configured name when the punctuation around it addresses it: a comma directly after it, a comma directly before it, or the name as a whole sentence with its own sentence mark. The rule reads Parakeet's punctuated tokens and holds no word list, so it is the same in every language. A mention inside a sentence ("I told Max about Jarvis") leaves the gate closed. While muted, everything heard stays on the machine.

**Basis:** Denis's resolution of F7 and F8 on 2026-11-10; tests over each rule form and its mentions; measurement E6 (30 addressing and 30 mentioning sentences, English and a second language) reports precision, recall and false wakes per hour.

**Status:** decided by Denis; E6 pending. Superseded for the muted gate by D-539 (the address classifier) and entirely by D-542.

## D-069 End of turn without word lists

**Date:** 2026-11-10

**Decision:** The inputs of the end-of-turn policy.

**Chosen option:** The policy fuses Smart Turn with prosody, length and the closing punctuation mark of the transcript. The marks (ellipsis, trailing comma, full stop, question mark, exclamation mark) are the code constant `CLOSING_MARKS`, the same across European languages, and enter as features. The word lists, the lexical hold, `t_hold_ms`, `TokenClassifier`, `wh_or_aux_question` and `words.conjunction` and `words.preposition` leave. The calibrator learns every weight from the logged pauses, so a cue without predictive value fades to a near-zero weight, and it fits every threshold, `lo` and `hi` included, under `risk_budget` (0.05). `user_thinking` remains the low-`p_end` hold, shown as HOLDING. The rule version is `eot-3`; the config starts `lo` at 0.3 and `hi` at 0.9.

**Basis:** Denis's resolution on 2026-11-10 ("slightly longer, like before"); measurement E1 replays the 166 stored pauses with and without the word features and compares Smart Turn alone against Smart Turn plus punctuation.

**Status:** decided by Denis; E1 numbers in the replay report

## D-070 The first line drafts at the pause on a warm spare session

**Date:** 2026-11-10

**Decision:** When and where the turn's first line is worded.

**Chosen option:** At each pause onset `Voice.draft` has `LineDrafter` draft the first line from the speaker runs heard so far, on a warm spare Haiku session (role `voice`, the voice prompt, no tools) that is connected ahead; a replacement spare connects at once, and each spare serves one draft. A resume discards the draft. At commit the draft plays when its source words cover the committed words (`covers`: the drafted words begin with every committed word, in order); a fresh line is worded when they fall short. A draft lives only in memory, so a discarded draft reaches no history, no `TurnLog` and no context.

**Basis:** `research/notes/line_draft.md`, `tools/draft_probe.py` on 2026-11-10, 20 live drafts per variant: the warm spare answers in a median 1.28 s (p90 1.85 s) and covers 0.673 of the 65 logged commit pauses; a single-use session answers in 1.80 s (p90 2.39 s) and covers 0.398. Onset-to-commit time over those pauses: median 1.69 s. A draft started at every onset is discarded at a resume in 101 of 166 pauses (0.608).

**Status:** decided by the orchestrator

## D-071 Voice identification with CAM++ and 2-second padding

**Date:** 2026-11-10

**Decision:** How a speech segment becomes a speaker embedding.

**Chosen option:** `SpeakerEmbedder` runs CAM++ (D-064) and pools the model's frames over windows of 2 seconds (`POOL_SAMPLES`). `embed` repeats the samples cyclically up to the next multiple of 2 seconds, so every clip reaches the model as whole windows and its embedding follows its speech; every vector is normalised to unit length. A 3-second clip embeds in 52 ms and the extractor loads in 0.17 s at 336 MB peak RSS, inside the 6 GB ceiling.

**Basis:** `research/notes/speaker_embedder_e3.md`. The cosine of the first L seconds of one 6-second clip against the whole clip, without padding: 2.0 s 0.847, 2.5 s 0.039, 3.0 s 0.188, 4.0 s 0.948, 5.0 s 0.165. With the padding of `embed`, two 8-second clips score 0.44 and 0.32 at 0.5 s, 0.79 and 0.75 at 2 s, 0.86 and 0.85 at 3 s, 0.92 and 0.95 at 4 s, 0.98 and 0.99 at 6 s, with vector norms of 17 to 30 throughout. Timings: Denis's 166 pause clips, 20 runs per clip length.

**Status:** decided by the orchestrator

## D-072 Pooled tracks, Hungarian assignment, corrections that recalibrate the bands

**Date:** 2026-11-10

**Decision:** How segments become people, and how the identity bands improve.

**Chosen option:** `TrackAssigner` pools the segments of a conversation into anonymous tracks, each track's mean weighted by seconds; a segment joins the current track unless another track matches it better by 0.10; a segment of at least 1.5 s that matches its track below cosine 0.25 opens a new track; tracks whose means agree at cosine 0.35 merge. Tracks map to people one to one with the Hungarian algorithm, each track carrying its own unknown column priced at one minus `t_lo`. The bands start at `t_hi` 0.45, `t_lo` 0.25 and tie margin 0.03, and the owner enrols on 6.0 seconds of speech; a `tentative` score updates nothing. When a person corrects an attribution, the mind calls `correct_speaker`; the nightly `IdentityPass` moves each corrected embedding to the right gallery, recomputes the centroids and refits the three values from confirmed and corrected labels, each fit averaged with its starting value by the scores behind it. A voice that gives a name or holds a conversation with Jarvis becomes a permanent guest; every other voice is forgotten at conversation end; a permanent guest nobody spoke with for 30 days is deleted. With the embedder absent every segment labels as the owner with band `assumed`.

**Basis:** Denis's resolutions F3 and F6 on 2026-11-10; the same-voice and different-voice cosine scores of `research/notes/speaker_embedder_e3.md` (pooled tracks of the same voice: 5th percentile 0.46 to 0.72; different voices: at most 0.15); the corrections replace a recording session as the source of the bands.

**Status:** decided by Denis; band accuracy grows with the corrections people make

## D-073 Per-person memory with privacy

**Date:** 2026-11-10

**Decision:** How memories know who said them, whom they concern and who may hear them.

**Chosen option:** `memories` carries `speaker_id`, `subject_id` and `visibility` (`private` or `shared`); `turns` carries `person_id` and `addressee_id`. The sleep ingest writes the three attributes on every memory, `PersonLabels` validating each label against the speakers of the transcript. The paradigm's common part states the rule: Jarvis raises a person's private memories when that person asks, and when someone else asks it checks with the person the memory is about, whose own confirmation counts only in a voice with identity band `known`. `Retriever` applies the same rule to automatic injection: a private memory joins the candidates when its subject is present with a `known` band or the turn names its subject (the recorded name, the person's aliases or the names learned for them). The lexicon's terms belong to `shared`, and each alias to the person whose speech produced it; the matcher loads shared terms plus the aliases of the people present.

**Basis:** Denis's resolution F4 on 2026-11-10; tests of the naming rule with a partial name and a guest label; a sleep test on a two-person transcript with a colleague's opinion stored with the colleague as speaker and subject.

**Status:** decided by Denis

## D-074 Memory tiers within one token budget

**Date:** 2026-11-10

**Decision:** How memory reaches the mind.

**Chosen option:** Four tiers. Tier 1, the core (conduct and safety rules, style, standing promises, open threads, important recent facts, in that order), enters the session prompt once as `[Core]`; `CorePass` ranks it within `memory.core_budget_tokens` (25000). Tier 2, memories similar to the turn at cosine 0.68 or above, enters per turn as `[Memory]`, each memory once per session until a handover, under the runaway guard `memory.recall_guard_items`. Tier 3, one line per topic, enters the session prompt as `[Index]` through `MemoryIndex`. Tier 4, the archive, is reached through `recall_deep`, which returns any memory, repeats included. The tiers replace the fixed injection counts.

**Basis:** Denis's resolution F11 on 2026-11-10; measurement E7 reports the tokens of the core set `CorePass` selects on `data/jarvis.db` and the mind's first-token time with it; the guard value follows the largest per-turn tier-2 count on the logged turns.

**Status:** decided by Denis; E7 pending

## D-075 Auto mode for workers, set per instance

**Date:** 2026-11-10

**Decision:** Which sessions may write.

**Chosen option:** Each Jarvis instance has one wiki and one `claude.permissions` value. `safe`, the shipped default, opens every session read-only (`setting_sources=[]`, `permission_mode="dontAsk"`, the four mutating built-ins disallowed). `auto`, set in a local config, opens worker sessions with `setting_sources=["project"]`, `permission_mode="auto"`, the mutating tools available and the project's CLAUDE.md files loaded; the mind, the voice, the line drafter and every internal pass stay `safe`. In both modes `strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false` and `WikiConfinementHook` on every read tool hold. In `auto`, a worker's writes rest on the auto permission mode and the project settings of its folder.

**Basis:** Denis's resolution F9 on 2026-11-10; `tests/sdk/test_client_factory.py` over the built options per role and mode; five independent verifiers check that every role other than `worker` opens `safe` and that MCP servers and connectors stay off.

**Status:** decided by Denis

## D-076 Three pages and no spend display

**Date:** 2026-11-10

**Decision:** The pages of the terminal and what the status shows.

**Chosen option:** The brain view has three pages: Brain, Transcript and Work. The ledger page and every spend display leave; the budget ledger keeps guarding the caps. A two-row `StatusBar` is docked on every page: the state word (LOADING, LISTENING, HEARING, HOLDING, THINKING, SPEAKING, MUTED, CLOSING), the elapsed time, the microphone level, the flags and the date, then the heard text, the thinking progress or the clause. SPEAKING shows only while samples reach the audio device (`PlaybackChanged`); THINKING shows from commit until the first samples and between lines of an open reply. The Work page shows what each agent is doing, the heartbeat ticks, the maintenance passes and the recalled memory. Every line on every page wraps within its widget; the transcript shows speaker labels; the live partial holds three rows; the margins widen; the text keeps the terminal's font. The mind and the voice each report `ready`, `usage_paused` or `failed` before the input opens.

**Basis:** Denis's resolutions F2 and F10 on 2026-11-10; `research/notes/ui_round3.md`; `tools/tui_harness.py` screenshots of startup, thinking, speaking and closing.

**Status:** decided by Denis

## D-077 Pocket TTS unchanged after the listening test

**Date:** 2026-11-10

**Decision:** Whether the speech engine's output is shaped.

**Chosen option:** The Pocket TTS voice `stuart_bell` speaks every clause as synthesised. The delivery tags, the `Delivery` record, `SpokenClause.delivery` and the delivery step of `ReplyReader` leave, and `speech.delivery` retires. A better expressive engine waits in `docs/BACKLOG.md`.

**Basis:** Measurements E8 and E9 (`research/notes/expressive_tts.md`, `research/notes/delivery_samples.md`, `tools/delivery_samples.py`): temperature, `frames_after_eos`, spliced pauses and punctuation shaping gave no audible difference, and time-stretch (D-063) sounded artificial. Denis's resolution F5 on 2026-11-10.

**Status:** decided by Denis

## D-078 The voice keeps the mind's meaning through a prompt rule

**Date:** 2026-11-11

**Decision:** Who guards the meaning of the voice's wording of the mind's sentence.

**Chosen option:** The voice prompt (`config/prompts/voice.md`) carries one rule in its answer section: the mind's sentence is the truth of what Jarvis says, and the voice keeps its facts, names, numbers and its yes or no exactly as written. `Voice` judges no content: the check of numbers, capitalised names and negations (`_missing`) and its re-ask leave. The retry that remains fires when a query fails or returns an empty reply, and a worded reply is spoken as it arrives. The rule's wording enters the reviewed list of `tests/personality/test_prompt_phrasing.py`.

**Basis:** Denis's decision on 2026-11-11 (`docs/PLAN.md` section 1); the logged case, where "I've noted it" was spoken as "I haven't noted it, so it's not saved"; the check read "I'll" as a name and dropped real sentences; an API check of the logged cases through real Haiku with the real voice prompt.

**Status:** decided by Denis

## D-079 Timeout and retries for the live roles

**Date:** 2026-11-11

**Decision:** How fast Jarvis reports that Claude is unreachable.

**Chosen option:** `claude.request_timeout_s` (5) and `claude.request_retries` (1) reach the CLI of the mind and the voice sessions as `API_TIMEOUT_MS`, `CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS` and `CLAUDE_CODE_MAX_RETRIES` (`LIVE_ROLES` in `sdk/client_factory.py`). Every other role, workers, sleep passes and heartbeat included, runs with the CLI's defaults. In `sdk/sdk_session.py` a result with `is_error` and subtype `success` raises `ConnectionTroubleError` after its `RunResult`, unless `interrupt()` cut the query, so the voice, the mind and the drafter take their existing trouble path and the connection-trouble line follows within about 5 s.

**Basis:** Denis's decision on 2026-11-11 (`docs/PLAN.md` section 3); `research/notes/network_silence.md`: with Wi-Fi up and no internet the CLI retried for about 30 s per request and returned an error result that Jarvis read as an empty reply.

**Status:** decided by Denis

## D-080 Typed input: identity and typed mode

**Date:** 2026-11-11

**Decision:** How a typed line enters the conversation and how Jarvis answers it.

**Chosen option:** A typed line reaches the mind, the voice and the code as `[Typed]: ...`, an input marker. Identity is unverified: a name the writer gives holds for the conversation, and private memories stay locked for typed turns through `typed=True` in `Retriever`. Replies carry no marker. `TypedMode`, one shared flag, turns on when a typed line arrives and off when a spoken turn commits; it is off at startup. `SpeechRouter` sends every reply (first lines, asides, answers, task results) to the text output while it is on and to Pocket TTS otherwise; the pipeline and the voice's wording are the same in both modes. Typing works while the microphone is muted, and the status bar reads `typing` where it reads `speaking`.

**Basis:** Denis's decision on 2026-11-11 (`docs/PLAN.md` section 5); tests of a typed turn answered as text with no playback, a spoken turn after it spoken, and private memories absent from a typed turn's context.

**Status:** decided by Denis

## D-081 Hot reload keeps the conversation

**Date:** 2026-11-11

**Decision:** What Ctrl+R does.

**Chosen option:** Ctrl+R reloads Jarvis as a fresh process in the same terminal with the conversation continuing. `ReloadWatch` waits for the current reply to finish; `ReloadPreflight` checks that the new code imports (`uv sync` first when `pyproject.toml` changed) and a failure shows its error as a system line while the running Jarvis continues. A pass saves a `ReloadState` to `data/run/reload.json`: the conversation id and timestamps, the mind's and the voice's `HandoverState`, the mute state, `PeopleState` with the temporary guests and their voiceprints, the typed-mode flag, the core numbers and the requests of queued and running tasks. Shutdown skips the end of the conversation and its passes, and `os.execv` starts the same command line. The new process takes the file once, resumes the conversation, restores the state, and submits the saved tasks again from their original requests. Every other start stays as before. The mind's own "reload yourself" tool and a supervisor process stay out of scope.

**Basis:** Denis's decision on 2026-11-11 (`docs/PLAN.md` section 6); `research/notes/hot_reload.md`; tests of the save and restore of each piece of state, no `ConversationEnded` on reload and a broken import keeping the old Jarvis running.

**Status:** decided by Denis

## D-082 Core names are display names

**Date:** 2026-11-11

**Decision:** What names a running task.

**Chosen option:** `CoreNames` numbers running tasks "Core 1", "Core 2", ...: a task takes the lowest free number when it starts and returns it when it ends. The name appears in the brain view, the transcript's task lines and the Work page, carried by `WorkerEvent.core` and `WorkerTaskRecord.core`. The mind and the voice keep the task ids (`K-...`) in their context, so a task is addressed by its id in tools such as `cancel_task` and `task_status`; the paradigm and the prompts state that a core's work is Jarvis's own and speak of it in the first person. Task ids stay in the logs and the database.

**Basis:** Denis's decision on 2026-11-11 (`docs/PLAN.md` section 7, with the names shown in the UI only); tests of lowest-free numbering with reuse after a task ends and of the UI lines without `K-` ids.

**Status:** decided by Denis; superseded by D-310 for the numbering, a task keeps its number for the run

## D-083 The memory pass keeps task ids

**Date:** 2026-11-11

**Decision:** Which task identifier the sleep ingest and the lessons capture read.

**Chosen option:** The transcripts of the memory pass and the lessons capture keep task ids (`K-...`) in the delivered-answer lines, the `[Task]` lines and the task table, as `config/prompts/sleep_ingest.md` and `config/prompts/lessons_capture.md` describe them. Core numbers are reused across tasks, so an id identifies one task for the whole record.

**Basis:** Denis's decision on 2026-11-11 (`docs/PLAN.md` section 7); core numbers repeat once a task ends and task ids are unique.

**Status:** decided by Denis; superseded by D-310 for the reason, core numbers are unique for the run and task ids stay the memory pass's identifiers

## D-084 One mind with two speeds

**Date:** 2026-11-12

**Decision:** How many Claude models take part in a conversation, and who writes the words the room hears.

**Chosen option:** Jarvis is one mind with two speeds (`.claude/memory/project-jarvis-round6.md`). System 1 is one model as mind and voice: role `responder`, Haiku at `responder.effort` `medium` in the shipped config, one session per conversation, its text spoken as written by `Voice.speak`. The model and the effort are config values (`claude.roles.responder`, `responder.effort`, `claude.roles.reflect`, `reflection.effort`). System 2 is role `reflect`, Opus at `reflection.effort` `medium`, a silent session that reads what System 1 heard, said and did and returns thoughts through `pass_thought`. The code holds one responder session and one reflection session per conversation, and this supersedes the two-model routing of D-004, D-053, D-062, D-066, D-070 and D-078.

**Alternatives considered:**
1. A Sonnet mind with a Haiku voice wording every sentence (D-062): the room heard each line twice, and every sentence had a second author.
2. A first line drafted on a warm spare session (D-070): the draft was worded from partial words before the mind had decided anything.
3. A single session: the words of a turn are final as they are spoken, and a second look at them waits for the reply to end.

**Reason:** One author per spoken word removes repetition and contradiction; the measurements in `research/notes/model_latency_2026-11-12.md` show Haiku and Sonnet reach the first word in about the same time, Haiku generates about 1.4x faster, and effort `low` saves nothing.

**Status:** decided by Denis

## D-085 Worker results reach System 1 as a task injection

**Date:** 2026-11-12

**Decision:** Who words a finished worker task's answer.

**Chosen option:** A task System 1 started (`started_by="quick"`) becomes a `SpeechProposal` whose injection is one `[Task]` line holding the worker's summary, `speech` and `detail` whole, or its error. When the gate accepts it, `Responder.inject` sends that line through System 1's session and System 1 tells what matters now in its own words, through the normal speaking path; the assistant turn is recorded with `end_of_turn_mode="proactive"` and the task id. A `<|nothing|>` answer leaves the task still to tell. This supersedes D-008 and adopts backlog item 21a.

**Alternatives considered:**
1. The worker's `speech` spoken verbatim past System 1 (D-008): a cut delivery left System 1 with only the heard part.
2. A separate summary pass: another model and another latency on the path to speech.

**Reason:** System 1 holds the whole result and decides what to say and when; every spoken word keeps one author.

**Status:** decided by Denis

## D-086 A second thought steers System 1 by interrupt

**Date:** 2026-11-12

**Decision:** How a serious thought from System 2 reaches a running reply.

**Chosen option:** A `second` thought publishes `ThoughtPassed`, and `TurnController` routes it by state. While the owner speaks or pauses it waits and rides with the owner's turn as a `[Second thought]` line. While System 1 generates, `Responder.steer` interrupts the running query (text or tool loop), drains it to its aborted result, and sends the thought as the next query; `SpokenReply.steer` drops the units that wait, lets the clause that plays finish, stops the audio at the clause boundary, and speaks the steered answer as the next utterance of the same reply. With nothing generating, `Interjection.repair` answers it at once in `interjecting`. The controller publishes `ThoughtResolved` with fate `voiced` or `declined`, and the assistant turn records `end_of_turn_mode="repair"` when a steered answer spoke. A `background` thought queues, merges into one `[Background thought]` line, and rides with System 1's next turn.

**Alternatives considered:**
1. Waiting for the reply to end: the correction arrives after the person has acted on the wrong words.
2. Cutting the playing clause mid-word: `SpokenReply` stops at the clause boundary and keeps the audio whole.
3. Re-asking the whole turn from the start: loses the actions already taken and the words already said.

**Reason:** A wrong fact, figure, name or yes or no reaches the person as a natural self-repair while it still matters, and System 1 keeps the work it already did.

**Status:** decided by Denis

## D-087 `pass_thought` is System 2's only channel

**Date:** 2026-11-12

**Decision:** What of System 2's output reaches System 1.

**Chosen option:** `pass_thought(level, text, grounds)` is the one tool that carries anything from System 2 to System 1; every other word System 2 writes stays in its own session. A `second` thought requires `grounds` naming evidence outside System 2's reasoning (a tool result, a stored record, a person's own words in the lines), and a call without them is refused with a line that asks for the grounds or a `background` thought. A thought passed stays passed; the `[Reflection]` lines report its fate on the next pass. System 2's other tools are `start_task`, `tasks`, `task_result`, `subscribe`, `recall_deep` and the wiki `Read`, `Glob` and `Grep`.

**Alternatives considered:**
1. System 2 writing into System 1's session directly: two authors for the same reply.
2. A dedicated review pass between turns: adds a model call and a delay to every turn.

**Reason:** One channel with one shape lets System 1 treat a thought as its own and keeps System 2's reasoning private.

**Status:** decided by Denis

## D-088 Task ownership and subscriptions

**Date:** 2026-11-12

**Decision:** Which self sees which task, and what starts a System 2 pass.

**Chosen option:** `TaskRequest.started_by` is `quick` for a task System 1 started and `reflection` for System 2's. A System 1 task reaches System 1 as a proposal when it ends and System 2 through its `tasks` and `task_result` tools; `subscribe(task_id)` in System 2 makes that task's result also start a System 2 pass, beside its delivery to System 1. A System 2 task's result reaches System 2 alone and starts its next pass. Every pass opens with `[Tasks]` lines listing each queued and running task with its id, question, kind, effort, status, age, starter and subscription; the tally is a snapshot and the tools give the exact state. A conversation's end clears the subscriptions.

**Alternatives considered:**
1. Every task visible to both selves: System 1 answers for work that belongs to the other self.
2. A System 2 task announced to System 1: System 1 words a result that belongs to other work.

**Reason:** Each self carries its own work, and the subscription gives System 2 the result it needs without a second delivery path.

**Status:** decided by Denis

## D-089 Principles reach System 2 through core and memory

**Date:** 2026-11-12

**Decision:** How the owner's principles enter System 2's reasoning.

**Chosen option:** System 2's session prompt carries the `[Core]` lines and the `[Index]` lines from `ContextAssembler.reflection_blocks`, and its calibration section lists the active `reflection` principles and candidates from memory, best-supported first, with the bar line and worked cases. `reflect.md` states that the core principles arrive in `[Core]`, that the rest sit in memory and are reached through `[Index]`, the room's `[Memory]` lines and `recall_deep`, and that System 2 holds System 1's words and actions against them. The model judges which principle a passage of text concerns.

**Alternatives considered:**
1. Per-turn scoping of principles by keyword: code cannot know what words mean, and the lists miss and misfire.
2. Every principle in every pass: the prompt would carry the whole store each time.

**Reason:** The principles reach System 2 the way they reach System 1, through the core and through recall, and the model decides which one a moment bears on.

**Status:** replaced by D-221

## D-090 Language judgement belongs to the models

**Date:** 2026-11-12

**Decision:** Where the judgement of what words mean lives.

**Chosen option:** Every judgement of language is a model's, made in its prompt. The appraisal pass reads the conversation's turns and judges the owner's reactions; the character pass and its verifier judge drift and epistemic claims from `personality_character.md` and `personality_verify.md`; the memory prompts state that task progress lives in the task records and an episode records what was learned, decided and promised; and System 1's reply is spoken as written. `TurnSignalDetector` reads turn fields and embeddings alone, for interruption and engaged follow-up. `memory/injection_scan.py` is the one pattern list, the security guard against injected instructions from untrusted sources (D-057). Code moves text, records facts, routes events and measures time.

**Alternatives considered:**
1. Word lists and regular expressions over replies and memories: they miss paraphrases and fire on ordinary words.
2. Code that filters or trims model output: the model's text is the content.

**Reason:** The models read the text and judge it; the prompts state each rule as a positive instruction (D-067, D-069).

**Status:** decided by Denis

## D-091 Every loop ends and the loop watch reports a stall

**Date:** 2026-11-13

**Decision:** How a loop whose progress depends on the data reaches its end, and what the log holds when the event loop stops.

**Chosen option:** `SpeakerRuns._text` advances the index by at least one word on every pass (`index = max(index, before + 1)`), so a correction whose `end_ts` sits below its first word's `end_ts` consumes that word. `TranscriptPrinter.partial_rows` wraps at `width = max(width, 1)`, so a terminal reporting zero width wraps at one character. `LoopWatch` (`app/loop_watch.py`) stores the clock in `_beat` every `stall_s / 4` seconds on the loop; its `loop-watch` daemon thread wakes on the same interval and, when the beat stands still for longer than `stall_s`, appends one header with the wall-clock time and the stall length to `data/logs/stalls.log`, writes every thread's stack through `faulthandler.dump_traceback(all_threads=True)`, and logs one ERROR line. The first beat after a stall logs `Event loop resumed after <n> s` at INFO and arms the watch for the next stall; each stall writes one dump. `turns.loop_stall_s` (default 5.0) sets the stall length. `start()` sets the beat to the current time before the thread starts, and the thread stops when the `run()` task ends, so the watch reports stalls only while the beat runs.

**Alternatives considered:**
1. A timeout on each data-driven loop: the loops carry their own advance guard, and the watch reports the code that holds the event loop beyond it.
2. A dump on every watch wake: one stall fills the file with copies of the same stacks.

**Reason:** A loop that stalls on the event loop stops the timers, the terminal and every turn; the two guards keep each pass advancing, and the watch leaves the stack of every thread for the stall that follows.

**Status:** decided by the orchestrator

## D-092 Constant work per audio block

**Date:** 2026-11-13

**Decision:** How hearing holds the same cost in the tenth minute of speech as in the first second.

**Chosen option:** Four changes bound the work. `StreamingTranscriber` merges the partial jobs already waiting for an utterance into one transcription pass, and the queue holds the jobs that arrive during that pass. `UtteranceBuffer` extends one growing array as blocks arrive and returns a view of its filled part from `audio()`. The lexicon correction covers the tail `audio.partial_tail_words` words on the loop and joins them to the corrected prefix, which ends before any correction that spans the tail's first word, so a multi-word term stays whole. `NameGate.match_new` searches from the first token of the previous search's last word with `listen.wake_back_s` of earlier tokens as context, judges a name once a word or a punctuation mark follows it and judges each name window once per segment, and a pause stores its tokens once with each tick's features and token count. Step 3 closed on its unit tests under the owner's rule of 2026-11-13 (`docs/PLAN_R7_COMMON.md` 2.6b); the real-time after run sits outside the step. `research/notes/r7_hearing_measure.md` holds the before table: at minute 1 the queue depth is 1 and the loop correction is 1.81 ms; at minute 10 the queue depth is 85 and the loop correction is 14.13 ms over 1,372 tokens. The two rows show the queue growing with the length of the utterance and the loop-side correction growing with the token count.

**Alternatives considered:**
1. Dropping the waiting partial jobs: the transcript loses the words of their chunks.
2. Concatenating every block at each `audio()` call: 11.01 ms per call at 600 s.

**Reason:** The unit tests prove the merge, the shared-memory buffer, the once-judged name and the once-stored tokens, and the before rows record the growth the four changes bound.

**Status:** decided by the orchestrator

## D-093 Long speech is transcribed in bounded windows

**Date:** 2026-11-13

**Decision:** How a final transcript keeps its memory cost in proportion to a window, so the cost follows the number of windows.

**Chosen option:** `WindowedPass` (`speech/windowed_pass.py`) transcribes consecutive windows of the utterance and joins the results on the utterance clock. A window ends at the end of the longest silence that overlaps its second half; when no silence overlaps its second half, the window ends at `audio.final_window_s` and the next window starts `audio.final_overlap_s` earlier. The join keeps the earlier window's copy of each repeated word. Audio within one window takes one pass. `mx.clear_cache()` runs between windows. The silences are the VAD stretches of at least 200 ms that `SpeechInput` and `MutedNameSearch` keep for the open utterance and clear with it. `StreamingTranscriber._final` and `_batch` call `WindowedPass`. `audio.final_window_s` is 30.0 and `audio.final_overlap_s` is 2.0. Step 4's bounds (1.5 GB per window, 2 GB at 600 s) are read as the cost above the loaded model: the Parakeet model holds 1.24 GB resident, and a final pass peaks at about 2.6 GB including it (2573 MB at 30, 300 and 600 s). `research/notes/r7_hearing_measure.md` holds the table: one pass over 30, 60, 90, 120 and 180 s peaks at 2573, 2881, 2983, 3072 and 3790 MB, over the resident model by 1337, 1645, 1748, 1836 and 2554 MB. The windowed pass over 300 s runs in 5.65 s and over 600 s in 11.91 s, both at 2573 MB peak and 1337 MB over the resident model; the resident model reads 1236 MB. The step's 2 GB bound reads as the transient over the resident model: MLX counts the resident weights in the peak, so the 1337 MB transient sits under 2 GB while the peak including the model reads 2573 MB. The three joins on 120 s keep every word of each later window once: join 1 at 30.00 s is the overlap join and keeps the earlier copy of the five repeated words, and joins 2 and 3 start inside silence stretches.

**Alternatives considered:**
1. One pass over the whole utterance: 6,648 MB peak over 300 s (`research/notes/audit_runtime.md` A3), above the 6 GB ceiling for every local model together.
2. A fixed split at a chosen length: the cut lands inside a word and the two windows word its edges differently.

**Reason:** The measurement picks the 30 s window at the 1.5 GB transient, and the windowed pass holds that transient at 300 and 600 s while the join keeps each word once.

**Status:** decided by the orchestrator

## D-094 System 1 mutes itself with the `mute` tool

**Date:** 2026-11-13

**Decision:** How Jarvis steps back when the speech in front of it belongs elsewhere.

**Chosen option:** System 1 answers in one of three ways: an action with its sentence first, an answer, or `<|nothing|>` with a `mute` call when the speech belongs elsewhere. `mute` is the only way Jarvis mutes itself; a silent reply to a passing remark keeps it listening. `config/prompts/responder.md` carries the `## Stepping back` passage and the three-item reply list, and `src/jarvis/brain/jarvis_tools.py` carries the `mute` description. `tests/turns/test_live_mute.py` (marked `sdk`, run by hand) runs eight invented scenarios on the real Haiku model as a diagnostic for reading System 1's replies, and `research/notes/r7_mute_measure.md` keeps the replies of round 7's three runs as a record. The `mute` result reads `Listening stops when this reply ends; the reply ends here.` The wake rule stays as built: the name followed by a comma brings Jarvis back.

**Alternatives considered:**
1. A code rule that mutes on silence: muting is System 1's act through its tool, and a silent reply keeps Jarvis listening.
2. An apology after a mistaken wake: the owner wants silence in that moment.

**Reason:** The prompt states the principle, the tool is the one way Jarvis mutes itself, and Jarvis learns the boundary cases from the owner's corrections (`docs/PLAN_R7_COMMON.md` 2.6d).

**Status:** decided by the owner

## D-095 The early reply is adopted by audio coverage

**Date:** 2026-11-13

**Decision:** When the reply started at the pause carries the committed turn.

**Chosen option:** `Responder.mind` adopts the early reply when `early.audio_end_ts >= speech_end_ts - responder.early_tolerance_ms / 1000`, the reply belongs to the same conversation and it carries its withdrawn mark unset. `PartialTranscript.audio_end_ts` is the time of the last audio sample the partial covers. `StreamingTranscriber` sets it from the streamed samples, `SpeechInput` publishes it on the partial, and `UtteranceTracker` passes it to `Responder.anticipate(heard, audio_end_ts)`. The commit passes the VAD stop time to `Responder.mind(turn, speech_end_ts)`, and a typed turn passes `None`. `responder.early_tolerance_ms` defaults to 120. `EarlyReply` holds `audio_end_ts` and `started_ts`; `early_reply.py` holds the `words` helper, and the adoption reads audio coverage. INFO lines record the start, the first text, the adoption, and the drop with its coverage and the speech end.

**Alternatives considered:**
1. A word-prefix comparison: the final pass words the same audio differently, and the comparison turns away replies that cover the speech.
2. A looser word match: code judging language.

**Reason:** Audio is what the two transcripts share; a reply covering the last audio sample answers the committed turn, and the tolerance absorbs the stop-edge delay.

**Status:** decided by the orchestrator

## D-096 One acknowledgement per act

**Date:** 2026-11-13

**Decision:** How many times System 1 acknowledges a tool call.

**Chosen option:** The sentence before a tool call is the acknowledgement. `config/prompts/responder.md` states that the sentence is the acknowledgement, that System 1 speaks after a result which holds something new, and that the reply ends at a result which confirms what System 1 said it would do. The `## Remembering` passage states that the call's result confirms the saving and the reply ends there. Four tool results close with `You already said so; the reply ends here unless more was asked.`: `remember` (`Saved. ...`), `introduce` (`<label> is <name> from now on. ...`), `correct_speaker` (`Recorded: <speaker> spoke that turn. ...`) and `forget_person` (`<name> and their voice are forgotten. ...`). `start_task` states that the task runs in the background and its result arrives later. `mute` returns `Listening stops when this reply ends; the reply ends here.` Each of those replies carries one sentence before the call.

**Alternatives considered:**
1. A prompt prohibition on words like "Noted": a positive rule states when to speak after a result.
2. Bare confirmation results: a bare confirmation invites a second acknowledgement.

**Reason:** The words of one act reach the person once, and the sentence before the tool carries the acknowledgement.

**Status:** decided by the orchestrator

## D-097 A committed turn carries its words

**Date:** 2026-11-13

**Decision:** How a committed user turn keeps the words the room heard.

**Chosen option:** `UtteranceTracker.decide` passes the last partial with the commit, and `CommitSequence.commit(mode, now, speech_end_ts, partial)` hands it to `voice` and `_written`. The final pass supplies the words. When the final transcript is empty and the last partial holds words, `_from_partial(partial)` stands in for it and the commit logs at WARNING `Final transcript empty; committing the last partial ({} words)`. `_from_partial` builds a `FinalTranscript` from the partial's text, raw text, words, tokens and corrections, with `t_start` at the first word and `t_end` at `partial.audio_end_ts`. When both carry an empty text, the commit logs at INFO `Nothing heard; no turn committed`, ends with the user turn unrecorded, and `voice` returns at the empty `finals` list before the reply is recorded. `WindowedPass` trims a trailing non-speech stretch that runs to the end of the audio to 0.25 s of that stretch before the pass (`_drop_trailing_silence` in `speech/windowed_pass.py`). On 2026-11-11 at 20:25:54 a turn committed on `hold_expired` carried an empty text; its 5.324 s clip holds about 3.5 s of speech and 1.8 s of held silence, the batch pass over the whole clip returns `''`, and the same 3.4 s of speech returns the sentence.

**Alternatives considered:**
1. Recording a turn with an empty text so the state machine moves on: the mind receives a turn with empty text.
2. Running the final pass over the whole clip: the held silence at the end returns `''`.

**Reason:** The partial holds the words the room heard, and each committed turn reaches the mind with the words of the speech it covers; the trim removes the held silence before the pass.

**Status:** decided by the orchestrator

## D-098 Typed in, typed out

**Date:** 2026-11-13

**Decision:** Where a reply is written and where it is spoken.

**Chosen option:** `SpeechRouter.say` is the one show-or-speak switch. While `TypedMode.on` it hands the clauses to `TextSpeechOutput`, which publishes a `ClauseStarted` for each clause as it arrives, so the live area shows it, and when the reply ends or is stopped writes the reply as one transcript entry through its writer (`ui.write`); a spoken turn hands the clauses to Pocket TTS. `CommitSequence.text` sets `typed.on`, writes the user turn on the text channel, and records the assistant turn on the text channel with the words shown. `CommitSequence.voice` clears `typed.on` when a spoken turn commits. An injection keeps the mode of the moment: `Interjection` records its assistant turn on the text channel while `typed.on` is set, and its clauses follow the same switch. A `<|nothing|>` reply to a typed line ends with the transcript quiet.

**Alternatives considered:**
1. A second reply path for typed turns: one pipeline reaches the switch at the end.
2. Showing the text and speaking it: the owner types in quiet places.

**Reason:** One switch reads the mode of the moment, so the answer matches the keyboard or the voice that carried the turn.

**Status:** decided by the orchestrator

## D-099 The partial correction tail is 50 words

**Date:** 2026-11-13

**Decision:** How many of a partial's last words the lexicon corrects again on each partial.

**Chosen option:** `audio.partial_tail_words` is 50, a stated default. The words before the tail
keep the correction they received when they left it, and the settled prefix ends before any
correction that spans the tail's first word. The value stands without a measurement under the
owner's rule of 2026-11-13 (`docs/PLAN_R7_COMMON.md` 2.6b): the ten-minute real-time run that
would measure it waits on the clock.

**Alternatives considered:**
1. 200 words, the plan's first default: four times the per-partial correction work on the loop.
2. Correcting every word of every partial: the loop cost grows with the length of the speech
   (`research/notes/r7_hearing_measure.md`, 14.13 ms at minute 10).

**Reason:** Fifty words is the stated default for the span in which streaming Parakeet revises
its words, held until a measurement sets it, and the correction stays a constant cost per partial.

**Status:** decided by the orchestrator

## D-100 A quick test suite

**Date:** 2026-11-13

**Decision:** How the test suite's run time comes down while every test keeps its meaning.

**Chosen option:** The full suite took 71.49 s before the changes and 52.15 s after them on this machine, measured with `uv run pytest -q -p no:cacheprovider --durations=40` in `research/notes/r7_tests_speed.md`. Four levers moved the time. Every test keeps a fresh database copied from the session template, and the copies run with `PRAGMA synchronous = OFF` through `tests/db_template.py`. The system dictionary and the Parakeet vocabulary load once per process through `functools.cache` in `lexicon/word_sources.py`, and `OrdinaryWords` reads both sets from there. `VirtualClock.advance` yields with zero-length sleeps between woken sleepers and calls `settle()` once at the start and once at the end. The two TUI screenshot tests write their images under `tmp_path`. `pytest-xdist==3.8.0` is a pinned dev dependency; `addopts` keeps its marker expression and the suite runs serially, because a parallel run crossed 25 s in round 2.

Round 2's parallel runs read 22.66 s with two plan C context-assembler failures, 23.70 s green, 23.49 s green, and 28.59 s green; the discovery run read 24.50 s with one write-location failure from the `policy` run directory. The context-assembler tests pass in the two later runs. The final serial run reads 54.38 s (`57.620 total`).

**Alternatives considered:**
1. One database shared by every test: test isolation changes, and one test's writes reach the next.
2. `settle()` shortened to zero real waiting: 83 call sites in 10 test files await thread hops through it, and three turn-controller tests hang inside one `VirtualClock.advance` without the 1 ms wait.
3. `-n auto` in `addopts`: two round-2 runs finish under 25 s and one crosses it, so the serial default stays.

**Reason:** The measurements show where the time went and which lever moved it; the note holds the per-part database timings and both wall times.

**Status:** decided by the orchestrator

## D-101 A typed turn is marked as typed for the memory pass

**Date:** 2026-11-13

**Decision:** How the memory pass knows that a turn came from the keyboard.

**Chosen option:** `TranscriptRenderer.render` opens a user turn of channel `text` with `(typed at the keyboard)` after its turn id, so the line reads `[Person: <owner>]: [<turn_id>] (typed at the keyboard) <text>`. `config/prompts/sleep_ingest.md` and `config/prompts/lessons_capture.md` state that a turn whose text opens with that mark is `{owner}` writing at the keyboard, weighed as his own words like anything he says aloud. The reply label keeps the owner's name, because `PersonLabels` maps reply labels back to ids by the label text.

**Alternatives considered:**
1. A changed label `[Person: <owner>, typed]`: the label is the key the person-label validation reads.
2. Marking every text-channel turn, assistant turns included: an assistant turn is Jarvis's writing in every channel.

**Reason:** A typed line carries the channel already; the renderer states it in the transcript the memory prompts read, and the model weighs it with its prompt.

**Status:** decided by the orchestrator

## D-102 Recall returns memories; the deliberate search passes the privacy gate

**Date:** 2026-11-13

**Decision:** What automatic recall returns, and which turns the deliberate search may return.

**Chosen option:** `Retriever.recall` searches memories only: `_candidates` runs with `with_turns=False`. `recall_deep` searches memories and the turns of past conversations with `with_turns=True`, and every hit passes `_admitted`: a shared memory joins, and a private memory or a turn of a person other than the owner joins when that person is present with band `known` or named in `turn_text`. `recall_deep` takes `present: dict[str, IdentityBand] | None` and `turn_text: str` as keyword arguments with the strict defaults of nobody present and no names. `SearchHit` carries the speaker's `person_id`. The measurement in `research/notes/r7_privacy_measure.md` reads the last 200 user turns: 0 turns carry any injected id, 0 carry an injected turn id, and 0 carry injected turn ids alone.

**Alternatives considered:**
1. Raw turns in automatic recall beside memories: the gate checked memories and passed every turn.
2. Holding the decision until the measurement showed use: the decision rests on who said the words, whatever the count.

**Reason:** The memory pass quotes what matters into memories, so automatic recall reads memories; past talk stays reachable through the mind's deliberate search under the same privacy rule.

**Status:** decided by the orchestrator

## D-103 The log records events; words live at DEBUG

**Date:** 2026-11-13

**Decision:** What the log file records, and how private its files are.

**Chosen option:** `logging.level` in `config/jarvis.yaml` sets the file's level, `INFO` in the shipped config: `INFO` holds events, decisions and errors; `DEBUG` adds the words Jarvis heard and spoke and the text its models wrote. The lines of step 2.3 keep their event at `INFO` with ids and counts, and a second line at `DEBUG` carries the words. The sink opens with `diagnose=False` and `enqueue=True`. `cli._log_to` creates the logs directory with mode `0o700` and each log file with `0o600` through its opener; `Database._connect` creates a new database file with `0o600`, and its `-wal` and `-shm` files follow that mode; `MemoryStore` and `cli.py` create the data directory with mode `0o700`; `ReloadStore` writes its temporary file with `0o600` and replaces the old file. Files that exist keep their modes.

**Alternatives considered:**
1. Level `DEBUG` as the shipped default: the log carried 14,398 traceback lines with transcript text in 32,890 lines.
2. loguru's default `diagnose=True`: every traceback carries the local variable values.
3. A process-wide `umask`: it changes the mode of every file of every library.

**Reason:** The log records what happened; the words belong to a deliberate debugging level, and new files belong to the owner's account.

**Status:** decided by the orchestrator; its level setting is superseded by D-547

## D-104 Downloads and dependencies are pinned

**Date:** 2026-11-13

**Decision:** Which model files and package versions Jarvis downloads and installs.

**Chosen option:** `ModelFetcher` passes `revision=PARAKEET_REVISION` (`ed2b7e8c15f9aaa0b5772e2efb986255eaef7e15`) and `revision=SMART_TURN_REVISION` (`f766f81d3cfdf7737ac64aad813d91bbfd56bf93`) to `snapshot_download`, and checks the CAM++ speaker download against `SPEAKER_SHA256` (`357a834f702b80161e5b981182c038e18553c1f2ca752ed6cec2052365d4129b`). `VisionModelFiles` checks each of its three downloads against its SHA-256 in `MODEL_SHA256` before the file replaces the old one. A digest mismatch deletes the part file and raises. The eight runtime dependencies in `pyproject.toml` carry `==` versions from `uv.lock`; `pytest-xdist` is the one added dev dependency.

**Alternatives considered:**
1. The repositories' latest revisions: a download changes under the code between runs.
2. Version ranges: a sync installs a version the tests have yet to see.

**Reason:** The downloaded weights and the installed packages are the ones measured and tested on this machine.

**Status:** decided by the orchestrator

## D-105 Unknown persons read as unnamed guests

**Date:** 2026-11-13

**Decision:** How every reader treats a turn whose person the store has dropped, and what the paths that remove a person delete.

**Chosen option:** `GuestLetters` assigns `A` to `Z`, then `AA`, `AB` and on, in order of first appearance, and both `TranscriptRenderer` and `PersonLabels` use it, so an unknown id reads `[Guest A]` in the transcript and `Guest A` in a reply label, and the label maps back to that id. `LexiconCurator` reads an unknown speaker as `[Guest]`. The merge in `Enrolment._attach` moves the guest's turns to the named person through `TurnLog.reassign`. `Enrolment.forget` deletes the person's rows in `lexicon_aliases`, `lexicon_terms`, `lexicon_events` and `lexicon_revisions` through `LexiconStore.forget_person` and logs `Forgot person {} and {} lexicon rows`. A person's turns keep their ids and read as an unnamed guest; the person's memories stay stored, and the privacy gate admits a private memory only for a person whose names exist. The owner stays stored through every removal path. Pause audio clips and the prompt files under `data/run/` stay for plan D.

**Alternatives considered:**
1. Setting a removed person's turns to `person_id NULL`: NULL is the owner, so the person's words would read as the owner's.
2. Deleting the person's turns: the conversation's record loses what was said.

**Reason:** A turn can name a temporary guest id absent from the person store; every reader reads such a turn as an unnamed guest and carries on, and every removal path leaves the data in that shape.

**Status:** decided by the orchestrator

## D-106 Code keeps structure and passes language and text whole

**Date:** 2026-11-13

**Decision:** Which code sites that touch words stay, and which change.

**Chosen option:** Table rows 20 to 24 of plan B's step 4 change: an appraisal stores its quote whole, a duel outcome stores its labels whole, the character pass accepts a trait text and an example as the model wrote them, and a gist rewrite that keeps each earlier sentence verbatim is accepted whatever it adds. Rows 1 to 19 and 26 to 32 stay: each one parses a structure the prompt asks for, reads a file format, compares characters for a fact, selects whole records, or applies a numeric policy. `memory/injection_scan.py` stays as the security guard against injected instructions from untrusted sources (D-057).

**Alternatives considered:**
1. Larger slices in place of the removed ones: a cut with another number.
2. A sentence count on a gist rewrite: the earlier sentences staying verbatim is the structural rule, and the prompt guides how much to add.

**Reason:** Models judge language and their text reaches memory whole; code moves text, records facts, routes events and measures time (D-090).

**Status:** decided by the orchestrator

## D-107 Three large classes split behind the same public surface

**Date:** 2026-11-13

**Decision:** How the three large pass classes are divided.

**Chosen option:** `SleepAgent` (296 lines) composes `IngestPrompts`, `MemoryOpBuilder`, `ContestSelector`, `DecisionApplier` and `FaithfulnessCheck`. `CharacterPass` (267 lines) composes `CandidatePrompts`, `CandidateDecider`, `DecisionGate` and `TraitReviser`; `DUEL_FAMILIES` lives in `consistency_check.py`. `LexiconCurator` (175 lines) composes `HeardTurn`, `CurationState`, `AliasLifecycle`, `CurationQuery` and `CurationApplier`; `lexicon_curator._raw` stays as an alias of `HeardTurn.raw`. Each new class has one file in its package, a Google docstring stating its one responsibility, and a mirrored test file. The public class keeps its name, file, constructor signature and public methods, and the existing tests of that public surface stay as they are; `ContestedDraft` holds the candidate type both sleep classes read.

**Alternatives considered:**
1. Keeping each large file as one class: a reader meets several responsibilities in one file.
2. Splitting the public surface with the internals: every caller changes with the split.

**Reason:** Each file then holds one class with one responsibility, and behaviour stays as it was.

**Status:** decided by the orchestrator

## D-108 Schema 8 for open workers, places and intentions

**Date:** 2026-11-13

**Decision:** What schema 8 stores for plan C's open workers, and how an existing database reaches it.

**Context:** Plan C's request on `research/BOARD.md:606` asks for a worker task record with the words that started the task, its brief, its folder and writable paths, its delivery, its session, its rounds, its evidence, its places and its held state, and for remembered places and intentions.

**Chosen option:** Version 8 rebuilds `worker_tasks` with the twelve new columns and the kinds `code` and `write`, and adds the `places` and `intentions` tables with the index `intentions_open`. A version-1 to version-7 database migrates once, every row and rowid kept, after a snapshot of the database; the backups directory is created with mode 0o700 and each snapshot file with mode 0o600. `TaskStore` writes and reads the new columns, `held()` lists the held tasks oldest first, and `session(task_id)` returns the stored session id.

**Consequences:** A database opened by schema-8 code refuses older code: `Migrator.run` raises when `user_version` is above `SCHEMA_VERSION`.

**Status:** decided by the orchestrator

## D-110 Count caps leave and the dollar guard keeps its measured size

**Date:** 2026-11-13

**Decision:** What limits a worker session carries, and the size of its dollar guard.

**Context:** Models act with the Claude Code CLI defaults, and a count cap is a limit on a model's judgement. The one remaining guard on a worker's work is the dollar guard, sized at least ten times the measured normal cost. M4 read `data/jarvis.db` read-only and summed `sdk_runs.cost_usd` per `(effort, job_id)` for role `worker`.

**Chosen option:** The per-session tool caps leave with their keys, callers and tests: `workers.tool_cap` (15/30/50), `heartbeat.tool_cap` (4), `ToolBudgetHook` and `sdk/tool_budget_hook.py`. `RepeatBreakerHook` stays as the loop guard: the third identical `(tool, input)` call is denied. `workers.max_budget_usd` stays as the runaway guard for one worker session, sized by rule R4 as `max(current value, 10 × p99)` rounded up to the whole dollar for each effort with at least five tasks; an effort with fewer tasks keeps the current value. The measured table:

| effort | tasks | median | p90 | p99 | max | 10 × p99 | current | value under R4 |
|---|---|---|---|---|---|---|---|---|
| low | 10 | 0.1866 | 0.2335 | 0.2517 | 0.2537 | 2.5171 | 5.0 | 5.0 |
| medium | 12 | 0.2519 | 0.3822 | 0.3920 | 0.3924 | 3.9197 | 10.0 | 10.0 |
| high | 4 | 0.6884 | 1.4608 | 1.7523 | 1.7847 | 17.523 | 20.0 | 20.0 |

`config/jarvis.yaml` holds low 5.0, medium 10.0 and high 20.0.

**Consequences:** A worker's tool use runs on the CLI defaults. The repeated identical call and the dollar guard end a runaway run, and `research/notes/r7_hands_measure.md` holds the command and the numbers.

**Status:** decided by the orchestrator

## D-111 The worker policy travels in a settings file

**Date:** 2026-11-13

**Decision:** What bounds a session's reach, and how that boundary reaches the SDK session.

**Context:** The audit of the security judgement (sections 3 and 4) names the worker boundaries; questions 2 and 4 on the board settle Jarvis's own data, and M1 measures the rule form. The boundary holds identically under the SDK and under the CLI.

**Chosen option:** `WorkerPolicy` writes `<run_dir>/policy/<name>.settings.json` with mode 0o600. The JSON holds `permissions.deny` with a `Read(...)` and an `Edit(...)` rule per deny pattern, the rules `Bash(osascript:*)` and `Bash(shortcuts:*)`, and the sandbox key when the sandbox is on. Rules use the `//abs` form (`Read(//Users/x/.ssh/**)`, `Read(**/.env)`); M1 records that the form denies in the SDK. The deny list carries the credential patterns `~/.ssh/**`, `~/.aws/**`, `~/.gnupg/**`, `~/Library/Keychains/**`, `**/.env`, `**/.env.*`, `~/.netrc`, `~/.config/gh/**`, `~/.docker/config.json`, `~/.zshrc`, `~/.bashrc`, `~/.bash_profile` and `~/.zprofile`, and Jarvis's own data `<data_dir>/jarvis.db*`, `<data_dir>/backups/**` and `<config_dir>/local.yaml`; the logs stay readable. A worker whose task `writes` lists the Jarvis repository or its data folder runs with the three data patterns left out of its deny list. `FolderPolicyHook` enforces the same list for every role. `setting_sources=["project"]` and a folder's `CLAUDE.md` load only in a trusted folder; the Jarvis repository is always trusted, and `workers.trusted_folders` adds folders. In auto mode `WebSearch` and `WebFetch` stay in a worker's `tools` and leave `allowed_tools`, so each web call reaches the classifier.

**Consequences:** Every session, read-only or writing, carries the same credential closure. A write lands inside the task's write roots. Auto mode reviews each web call.

**Status:** decided by the orchestrator

## D-112 The sandbox default stays off for the owner's test

**Date:** 2026-11-13

**Decision:** Whether a writing worker's Bash commands run inside the SDK sandbox.

**Context:** M2, the sandbox probe on three worker-like tasks, sits outside the mechanical runs of section 3b and waits for the owner's own test. The credential deny rules and the folder-policy hook carry the boundary in the meantime.

**Chosen option:** The sandbox default is off. `worker_policy.py` holds `WORKER_SANDBOX: bool = False`, and a writing worker's settings file carries the credential rules, the folder hook and the folder root. When the value turns on, the settings file holds `"sandbox": {"enabled": true, "allowUnsandboxedCommands": false}` as a key of that file, and `ClientFactory` passes `settings=<path>` alone. The owner decides the value after his test.

**Consequences:** A writing task runs its commands unsandboxed while the deny rules and hook bound its files. With the sandbox off, a writing worker's `Bash` commands are reviewed by auto mode's classifier; the folder-policy hook and the settings file bound the file tools. The owner's test sets the next value, and `worker_policy.py` carries the constant.

**Status:** decided by the orchestrator

## D-113 A session's environment merges over the shell's

**Date:** 2026-11-13

**Decision:** How a session's environment is composed, and what Jarvis puts into its own environment.

**Context:** `claude_agent_sdk/_internal/transport/subprocess_cli.py:819-825` builds the child environment as the parent environment minus `CLAUDECODE`, plus `CLAUDE_CODE_ENTRYPOINT`, then `options.env`. `types.py` documents `env` as "Merged over the parent process's environment". `grep -rn "load_dotenv\|os.environ\[\|putenv\|environ.update" src` prints nothing.

**Chosen option:** Options add to and override the parent environment; the parent's other variables stay in place. Jarvis loads no secret into its own environment, so every secret stays in the shell that launched it. The test `test_jarvis_writes_no_secret_into_its_environment` walks `src/jarvis/**/*.py` and asserts that no file contains `load_dotenv`, `os.environ[`, `os.putenv` or `environ.update(`.

**Consequences:** A session inherits every variable the launching shell exported plus the options' own. A clean launching shell gives a clean session, and the source walk keeps the guarantee.

**Status:** decided by the orchestrator

## D-114 The folder is the root Jarvis reads anywhere in

**Date:** 2026-11-13

**Decision:** What `paths.wiki_dir` names, and the startup checks the folder carries.

**Context:** The owner's aim is `~` as the folder Jarvis works in. The key `paths.wiki_dir` stays for existing installs, and the wiki layout logic moves inside the optional section list.

**Chosen option:** `paths.wiki_dir` is the root folder Jarvis reads anywhere in. `paths.wiki_sections: list[str] = []` names the parts the heartbeat and gist passes read on their own; with an empty list those passes read no pages. `paths.folder_description: str = ""` says in words what the folder holds. `BodyFacts.home()` names the folder, adds the description when set and the sections when set, and states "I read anything in it myself, and my background tasks write in it where I am asked to." Preflight reports a missing folder as `folder <path> is missing`, and refuses every write location that is a symlink or carries a second hard link; the write-location registry of D-043 stays.

**Consequences:** An install with the default empty sections reads files through gists and deliberate reads. Every session reads anywhere in the root within the deny list, and its writes land in the folders its task names.

**Status:** decided by the orchestrator

## D-115 System 1 holds the read tools

**Date:** 2026-11-13

**Decision:** Whether System 1 opens with `Read`, `Glob` and `Grep` over its folder.

**Context:** Backlog item 14 asks System 1 to answer a simple question about a file itself. M5, the first-word timing with and without the read tools, sits outside the mechanical runs of section 3b.

**Chosen option:** `responder.read_files: true` is the default. `ResponderSession` opens with `tools=["Read","Glob","Grep"]`, `read_roots=[paths.wiki_dir]`, the deny list and the shared read settings file. With `read_files: false` it opens with an empty tool list. The default stands under section 3b, and the M5 note records the two medians and percentiles when the measurement runs.

**Consequences:** System 1 answers a simple file question with its own reads, bounded by `FolderPolicyHook`. The config key selects either tool set.

**Status:** decided by the orchestrator

## D-116 Schema 8 for the task brief, places and intentions

**Date:** 2026-11-13

**Decision:** What schema 8 stores for plan C's worker records, and how a database reaches the version.

**Context:** The brief, delivery, session, round, evidence, places and held fields of a task cross the component boundary, and plan E stores remembered places and intentions.

**Chosen option:** Version 8 rebuilds `worker_tasks` with the columns `said`, `done_when`, `cwd`, `writes`, `deliver`, `session_id`, `round`, `evidence`, `evidence_note`, `evidence_misses`, `places` and `held`, and the kinds `answer`, `research`, `code` and `write`. It adds the `places` and `intentions` tables and the index `intentions_open`. `Migrator` rebuilds the table through `_rebuild_worker_tasks`, keeps every row and rowid, and runs `PRAGMA foreign_key_check`. `TaskStore.upsert` writes the new columns, `_task` reads them, `held()` lists held tasks oldest first, and `session(task_id)` returns the stored session id.

**Consequences:** A version-1 to version-7 database migrates once on open and keeps every task. D-108 records the same schema and the snapshot of the database taken before the migration.

**Status:** decided by the orchestrator

## D-117 The brief and the admission of a writing task

**Date:** 2026-11-13

**Decision:** What a task carries, which requests start a writing task, and which folders it may reach.

**Context:** The owner says one thing and Jarvis starts the work; the worker reads the owner's words and the folders the task may change. A writing task starts from the owner's own request.

**Chosen option:** `start_task` carries `said` (the owner's words verbatim), `question`, `done_when`, `kind` (`answer`, `research`, `code`, `write`), `effort`, `cwd`, `writes` and `deliver` (`now` or `on_ask`). `TaskAdmission.admit` accepts a `cwd` and every `writes` folder inside the root folder or a trusted folder, resolved through real paths; a folder outside raises the refusal line and the task starts nothing. A task with `writes` runs as a writing task when `claude.permissions` is `auto` and the turn is the owner's own: typed (`channel == "text"`) or every speaker run in the owner's voice with identity band `known`. Every other request runs read-only with the line "Writing tasks need the owner's own request; this one runs read-only." or "Writing tasks need claude.permissions auto; this one runs read-only." The worker's user prompt carries `[Intent]` lines for `said`, `question` and `done when`, then `[Context]` with the folder and the write scope; the system prompt appends the kind's check list. `WorkerAnswer` carries `evidence` and `places`.

**Consequences:** The worker reads the owner's words word for word. A guest, an assumed voice and safe mode start read-only tasks, and the caller reads the reason line. Every writing folder lies inside the root or a trusted folder.

**Status:** decided by the orchestrator

## D-118 Worker sessions persist, close when idle and take messages

**Date:** 2026-11-13

**Decision:** How a worker session lives past its first answer, and how a message reaches it.

**Context:** Orchestrator answer 3 on the board; round 6 measured that `query()` sent during a tool loop reaches the model at the next step boundary (D-086).

**Chosen option:** A worker session persists: the worker role opens with session persistence, keeps its session open after the answer, and reopens with `resume=<session_id>` after an idle close or a reload. `workers.idle_close_s` (600) closes an open session with no query in flight after its last activity. `message_task` sends the message with `query()` on the live session and leaves a running query alone; a query sent during a tool loop lands at the next step boundary, and a query sent during text generation queues behind the running one. The reader reads until it has received one `ResultMessage` per query sent, counts sent against received, and delivers each result under its own key `<task_id>#<round>`. `cancel_task` keeps its interrupt. Every other role opens with `--no-session-persistence`.

**Consequences:** A follow-up reaches a running or finished task and its reply arrives as a new result of the same task. The owner can resume the session from the CLI because the session lives on disk.

**Status:** decided by the orchestrator

## D-119 Every worker step is seen and a quiet worker reaches System 2

**Date:** 2026-11-13

**Decision:** How Jarvis sees what a worker does, and how a quiet worker reaches System 2.

**Context:** Backlog item 22b asks for the steps of a running task. Code measures time; System 2 judges the work.

**Chosen option:** Every `ToolCall` becomes a `StepLine` and is kept in memory and published as `WorkerStep` on the bus. The line forms are `Read <file_path>`, `Edit <file_path>`, `Write <file_path>`, `Bash <command>`, `Grep <pattern> in <path or .>`, `Glob <pattern>`, `WebFetch <url>`, `WebSearch <query>`, and `"<name> " + json.dumps(input, sort_keys=True)` for every other tool; the whole input is kept. `WorkerSupervisor` compares each running session's latest activity with the clock every `tick_s` (30 s); past `workers.quiet_s` (300) it publishes one `WorkerNotice(kind="quiet")` with the minutes and the last step line, and arms again when a new step arrives. It skips a session with a waiting question and a session with no query in flight. `TaskRouting` turns a quiet or question notice into a `[Task]` line and starts a System 2 pass; the `[Tasks]` tally adds `| last step <age> ago: <line>`.

**Consequences:** System 2 reads what a worker is doing and hears when it stops advancing. One notice marks one quiet stretch.

**Status:** decided by the orchestrator

## D-120 A worker asks Jarvis and the answer arrives as its next message

**Date:** 2026-11-13

**Decision:** How a worker asks a question, and how the answer reaches it.

**Context:** M3, the long-waiting MCP probe, sits outside the mechanical runs of section 3b, so the fallback of step 9 item 4 is the built path.

**Chosen option:** Each worker session carries an in-process MCP server named `jarvis` with the tool `ask_jarvis`. `ask_jarvis` returns at once with a line that tells the worker to carry on with the work its question leaves open, to end its turn with a one-line status, and to expect the answer as its next message. The call marks the session busy, and `WorkerQuestions` publishes `WorkerNotice(kind="question")`. `WorkerQuestions.answer` calls `WorkerPool.message(task_id, answer)`, and the answer arrives as the worker's next message. System 2 answers from the conversation, memory and files with `answer_worker`, or passes a question only the owner can answer through `ask_owner` and System 1. The `MCP_TOOL_TIMEOUT` variable is absent.

**Consequences:** A question reaches Jarvis and waits for an answer only as long as the worker takes to finish its turn. The answer enters the session as a follow-up message.

**Status:** decided by the orchestrator

## D-121 The evidence check holds worker quotes against their files

**Date:** 2026-11-13

**Decision:** How a worker's quoted lines are checked before anyone relies on the result.

**Context:** A worker states numbers, dates and lines; the file holds the truth. Code reads files and compares text.

**Chosen option:** `EvidenceCheck.check` reads each evidence path relative to the task's folder when the path is relative, normalises whitespace as `" ".join(text.split())`, and counts a quote found when its normalised text occurs in the normalised file. A URL counts as a web quote and stays unchecked. The call returns the note `<found> of <checked> quotes found in their files`, with `; <web> web quotes unchecked` when any, and one line per miss naming its path, its line and the quote; an unreadable file reads `<path>: unreadable (<error class name>)`. File reads run on a worker thread. The note and the misses ride on `WorkerTaskRecord`, `WorkerEvent`, the proposal line and System 2's routing.

**Consequences:** Jarvis speaks a result beside the count of quotes found, and System 2 sees each miss. The check compares text and leaves judgement of meaning to the models.

**Status:** decided by the orchestrator

## D-122 Held results, round keys and the persisted delivered set

**Date:** 2026-11-13

**Decision:** When a result reaches the owner, and how a delivered result stays delivered.

**Context:** The owner can ask for a result later, a follow-up result arrives like the first, and a restart keeps the delivered state.

**Chosen option:** A done result with `deliver == "on_ask"` is held: the pool stores `held=True`, `turn_controller` proposes nothing, and System 1's context lists `<task_id> finished, held until <owner> asks: <question>`. `task_result` on a held record returns the result and calls `WorkerPool.release(task_id)`. `ProposalQueue.from_worker` sets `source_ref` to `<task_id>#<round>` when `round > 1` and to `task_id` for the first round, while `Injection.source_ref` stays `task_id`; `proposal_gate` admits each key once. `ProposalQueue.load(since)` loads `delivered_refs` for the last week from `proposal_store` at start, and a delivered result stays delivered across restarts. Intention and question proposals follow the worker rule, and `SHOWN_INJECTIONS` lists `task`, `heartbeat`, `intention` and `question`.

**Consequences:** A held result waits for the owner's question and leaves the context when he reads it. Each round has its own delivery key, and the proposals table carries the delivered set.

**Status:** decided by the orchestrator

## D-123 Places: where things are, with one line each

**Date:** 2026-11-13

**Decision:** Jarvis remembers locations as places in a store of their own; the folder tree stays out of the database.

**Context:** A worker's answer often names the folder that holds the thing asked for, and the owner asks about the same places again. `research/notes/audit_workers_folders.md` B9 records that no store held a location.

**Chosen option:** The `places` table (path primary key, `what`, `vector`, `last_used_ts`, `uses`, `created_ts`, `stale_ts`) holds one row per path with one line on what is there. `PlaceBook` ranks every place by the cosine of its vector with the query's plus one when the query occurs in its path or line, returns the best five, stamps the places it finds on disk as used, and stamps a missing path as stale with `| missing on disk` on its line. Places arrive from three sources: the `remember_place` and `find_place` tools, the `places` list of every finished worker answer (`PlaceBook.follow`), and the first-start survey. A place is stored when its absolute path exists and lies inside the root folder or a trusted folder. The `[Context]` lines of the best places join a worker's brief through `ContextAssembler`'s `places` callable.

**Consequences:** The owner asks "where are the grant drafts" and Jarvis answers with a stored place, its age and its use count, checking the disk each time. The tree itself is read by workers when a place is unknown.

**Status:** decided by the orchestrator

## D-124 The first start in a folder surveys it once

**Date:** 2026-11-13

**Decision:** With no place stored, Jarvis starts one read-only survey task at startup.

**Context:** A folder the owner starts working in has no stored places, and the first question about it reaches a worker with no context on the folder.

**Chosen option:** `PlaceBook.survey_if_empty(pool.submit)` submits one `TaskRequest` when `PlaceStore.count()` is zero: kind `research`, effort `low`, `started_by="reflection"`, `writes=[]`, with `SURVEY_QUESTION` asking for the top two levels and a project's obvious markers, and `SURVEY_DONE` asking for 15 to 30 places. Its places arrive through `follow()`; the rest of the answer is dropped. Later starts find the store populated and submit nothing.

**Consequences:** One worker task per empty places table, read-only, at startup.

**Status:** decided by the orchestrator

## D-125 Intentions: what Jarvis holds to do later

**Date:** 2026-11-13

**Decision:** What the owner asks for later lives in an `intentions` table, fires at its clock time or on its cue, and survives restarts and reloads.

**Context:** "Remind me at nine" and "tell me when we talk about the grant" had no home; `research/notes/r7_mind.md` 2.5 records it.

**Chosen option:** `IntentionStore` holds `add`, `open`, `due` and `close`. `IntentionClock` reads the due clock intentions every 15 s, proposes each as one `intention` speech proposal whose line reads `a reminder you held is due: <text>`, and closes it as done once the delivery ledger holds its id (D-128); one whose `due_ts` lies before the clock's start adds `(it was due at <time>, before you last started)`. Cue intentions reach System 2 as `[Tasks]: intention <id> waits for: <cue> | <text>` lines through the reflector's `lines` hook; System 2 judges the cue. System 1 holds and drops them with `hold_intention`, `list_intentions` and `drop_intention`, the time parsed by `TimeSense.parse`.

**Consequences:** A reminder is spoken once, from its time on, and an intention missed while Jarvis was closed fires at the next start with its original time stated.

**Status:** decided by the orchestrator

## D-126 The owner's way into a worker is the worker view

**Date:** 2026-11-13

**Decision:** A worker row in the work pane opens the live worker view inside Jarvis (D-193). The view replaced the Claude Code step-in on the owner's decision of 2026-11-13.

**Context:** The owner wants to follow and steer a worker while Jarvis keeps listening and speaking; the work pane listed workers as one unselectable line each (`research/notes/audit_workers_folders.md` A5).

**Chosen option:** The worker view (D-193) shows the worker's stream and sends the owner's words through `WorkerPool.steer` (D-196). Worker sessions persist for the features D-195 names.

**Consequences:** System 2 reads a `[Task]` line for each message the owner writes to a worker; the worker takes the words up at its next step.

**Status:** decided by the owner

## D-127 The reload tool, and Jarvis's own files as an ordinary writing folder

**Date:** 2026-11-13

**Decision:** System 1 reloads Jarvis through the Ctrl+R path with a `reload` tool, and a worker edits Jarvis's own files the way it edits any folder.

**Context:** The owner decided that editing Jarvis's internals carries no separate mechanism: a writing task whose `writes` lists the Jarvis repository or a folder under it writes there under the worker policy, `data/` included.

**Chosen option:** `ReloadTrigger` races the keyboard's request with its own event; `ReloadWatch` receives `trigger.wait` and `trigger.clear`, and the `reload` tool sets the trigger and returns `Reloading once the room is quiet.`. The single reload path keeps its idle wait and its preflight import check. `WorkerPolicy` leaves `<data_dir>/jarvis.db*`, `<data_dir>/backups/**` and `<config_dir>/local.yaml` out of the deny list of a worker whose task writes in the Jarvis repository (plan C answer 4, test `test_a_task_writing_in_jarvis_may_read_its_data`). The worker policy and the `reload` tool are the whole mechanism.

**Consequences:** A task that changed Jarvis's files ends, the owner asks for a reload, and the next process runs the new code.

**Status:** decided by the owner

## D-128 A reminder closes when it is delivered

**Date:** 2026-11-13

**Decision:** A clock reminder stays open until System 1 has spoken it, and one proposed but unheard is proposed again.

**Context:** The owner's need is met when he hears the reminder; a proposal can expire unheard, and the in-memory queue empties on a reload or a quit.

**Chosen option:** `IntentionClock` reads `ProposalStore.delivered_refs` each tick: a due intention whose id is delivered closes as `done`; one with a live proposal waits; every other one is proposed for 30 minutes, again after an unheard proposal expires, its line stating the original time. The gate refuses a delivered source ref, so the reminder is spoken once. `run` reads its clock as the run's start. `hold_intention` answers `<at> has passed; give a time still to come.` for a past time.

**Consequences:** A reminder due while the owner is away is proposed every 30 minutes until it is spoken; one due while Jarvis is closed is proposed at the next start.

**Status:** decided by the orchestrator

## D-130 Speaker labels anchored on the voice gallery, with a band per person

**Date:** 2026-11-13

**Decision:** How a run of speech takes a person's label, and how each person's identity threshold is set.

**Context:** On a recording that mixes a video, the owner and a synthetic voice, a single voice track pools the room's voices when labels follow tracks alone. The design anchors labels on the voice gallery and fits one band for each person's own voice.

**Chosen option:** `VoiceGallery.known(vector)` scores a unit vector against every centroid and returns the best person, that score and the runner-up's score when the score reaches the person's `high()` and leads the runner-up by `bands.tie_margin`. `low(person_id)` and `high(person_id)` return the larger of the global `t_lo` or `t_hi` and the person's entry in `SpeakerBands.per_person`; `band(score, person_id)` reads `known`, `tentative` and `unknown` from those values. `IdentityPass.person_bands` fits an unshrunk equal-error threshold for every person holding at least `MIN_PERSON_EMBEDDINGS` (5) gallery embeddings, and `run` stores the map in the bands. `TrackAssigner.place` keeps a run shorter than `MIN_EVIDENCE_S` (1.5 s) off the tracks when its best track scores below `OPEN_COS` (0.25); `join` adds a gallery-recognised run to its person's track and opens one for a run of 1.5 s or more; `merge` skips a pair whose gallery scores differ by `MERGE_VETO` (0.20) or more; `assign` shifts each person's cosine by that person's threshold above the global `t_lo`. `SpeakerLabeller` labels every gallery-recognised run with its person at that person's band and places every other run on the tracks. Replayed on the 28 real runs of a three-voice recording, the rule labels 23 of 23 clear runs (55.8 of 55.8 s), and the synthetic set scores 0.976 correct seconds. Read guest by guest, as the design counts, the synthetic set gives 38 false splits and 68 missed changes, the design's numbers. Each person carries a band of their own.

**Consequences:** A recognised run takes its person's label at any length, and each person's threshold follows their own voice. The replay totals and the per-run table stand in `research/notes/r7_speaker_replay.md`.

**Status:** decided by the orchestrator

## D-131 A speaker correction moves the stored turn

**Date:** 2026-11-13

**Decision:** What happens to a stored turn when someone in the conversation says a line was theirs.

**Context:** The memory pass runs after the conversation, when the roster and the segment embeddings are gone; the correction found there reaches the turn's stored person.

**Chosen option:** `config/prompts/sleep_ingest.md` asks the pass for `speaker_corrections`, each a `SpeakerFixDraft` holding the turn, the speaker as the transcript labels that person or by the name they give, and the words that make the correction. `PersonLabels.corrected` resolves each draft to a user turn and a stored person, keeps the first draft of a turn, logs each kept correction at INFO and each dropped one with its reason. The sleep pass calls `PassScope.correct_speakers`, which reaches `TurnLog.correct_persons` inside the pass's transaction: one `UPDATE turns SET person_id = :person_id WHERE turn_id = :turn_id AND speaker = 'user'` per turn, read back through `verify`. `SpeakerCorrector` receives the `TurnLog` and moves the stored turn as the `correct_speaker` tool records the correction. The `sleep_log` row of the pass records each moved turn in `attrs.speaker_corrections` as `turn_id`, `from_person_id` and `to_person_id`, in the same transaction, and the INFO line names both persons; the live tool's log line names both as well. A person a correction names by stored name becomes a label for the reply's items.

**Consequences:** Recall, the transcript renderer and `recall_deep` attribute the line to the corrected person. A pass that fails after the correction rolls the turn back with the rest of the pass.

**Status:** decided by the orchestrator

## D-132 FSRS stability from spaced use

**Date:** 2026-11-13

**Decision:** How a memory's strength grows when the memory is used.

**Context:** A strength that doubles on every recall reaches a cap after six recalls, and age alone then orders recall. FSRS models the spacing effect: a use after a long gap raises stability most, and a use soon after the previous one raises it little.

**Chosen option:** The `memories.strength` column holds stability in days, the time over which retrievability falls to 0.9. `scoring.retrievability(elapsed_days, stability)` is `(1 + FACTOR * elapsed_days / stability) ** DECAY` with `DECAY = -0.1542` and `FACTOR = 0.9 ** (1 / DECAY) - 1`. `scoring.next_stability(stability, elapsed_days, guard_days)` is `S * (1 + e^W8 * (11 - D) * S^-W9 * (e^((1 - R) * W10) - 1))` with `W8 = 1.8722`, `W9 = 0.1666`, `W10 = 0.796`, `D = GOOD_DIFFICULTY = 6.4133 - e^(0.8334 * 2) + 1` (about 2.118) and `R` the retrievability at the use; elapsed days below zero count as zero, and the result stays at or below `stability_guard_days` (36500, FSRS's maximum interval). `MemoryRepository.use(uses)` folds the uses in time order, raises `access_count`, moves `last_accessed_ts` to the later use and grows strength with `next_stability` over the days since the previous use. A new memory starts at `initial_stability_days` (14.0). The retrieval score multiplies `(0.15 + 0.85 * retrievability)`.

**Consequences:** A memory's stability grows most from a use after a long gap; a memory in the core counts no use while it sits there, and grows from recalls once it leaves; `strength` reads as days everywhere. The formula and its constants carry the source line of the FSRS defaults.

**Status:** decided by the orchestrator

## D-133 A use is an injection into an answered turn

**Date:** 2026-11-13

**Decision:** Which moments count as a use of a memory.

**Context:** The assistant `TurnRecord` holds `injected_ids` when Jarvis spoke words, and the session prompt's core memories ride on every turn. Whether a reply drew on a memory is a judgement of language, which code leaves to the models.

**Chosen option:** `UsePass` counts one use, at the turn's `created_ts`, of each injected memory that is active and holds no `core_rank`, for every assistant turn created after `kv[memory.uses_through_ts]`. The session prompt's core memories count none, and worker recall counts none because no spoken turn answers it. `TurnLog.answered_since(ts)` returns the assistant turns after the mark that carry injected ids, oldest first. The uses and the new mark, the newest turn's `created_ts`, commit in one `pass_scope`. On the first run, with no mark, the pass stores the current time and counts nothing. `PassScope.use` reaches `MemoryRepository.use`.

**Consequences:** Strength grows from the turns Jarvis answered aloud that carried the memory, and a recall nobody heard leaves the memory as it was.

**Status:** decided by the orchestrator

## D-134 Tiers by retrievability, pins, and an archive below 0.5

**Date:** 2026-11-13

**Decision:** Which memories hold the core, and when a memory leaves the active set.

**Context:** A core that admits facts by importance fills its token budget, and a fact or episode leaves the active set by supersession or an explicit archive decision alone. The owner asks Jarvis to keep a fact in mind at all times, and a note carrying `attrs.pinned` marks that request.

**Chosen option:** `CorePass` ranks five groups in order: conduct rules, style rules, pinned memories, open threads and facts. A memory carrying `attrs.pinned` joins the pinned group and stays in the core whatever its retrievability. A fact without a pin joins when `scoring.retrievability((now - last_accessed_ts) / 86400, strength) >= core_min_retrievability` (0.9). `core_budget_tokens` (25000) remains the runaway guard on the core's size. `MarkerResolver` carries `pinned: True` into the `add`, `update` and unresolved `anticipation` ops of a pinned marker. `DailyPass` archives every active episode and fact without a pin and outside the core whose retrievability is below `archive_below_retrievability` (0.5); the archived memory stays reachable through `recall_deep`. Over a simulated year on the owner's recorded use, the rule holds 69 core facts in 11,619 characters at day 365 with no memory archived, against 532 core facts in 99,760 characters and 793 archived episodes for the doubling rule; at day 30 it holds 75 core facts in 12,670 characters, against 151 in 25,323. Retrievability falls to 0.5 at 90.35 stability lengths, so a new memory (14 days) that recall leaves untouched archives after about 1,265 days, about 3.5 years. `MemoryIndex` keeps its lines, newest topic first, within `INDEX_GUARD_CHARS` (90,000 characters), ten times the 8,966 characters (179 lines) measured on the owner's store on 2026-11-13.

**Consequences:** The core follows use and recency, a pinned fact stays for good, and the archive keeps every memory reachable. The simulated tables stand in `research/notes/r7_memory_strength_measure.md`.

**Status:** decided by the orchestrator

## D-135 Lessons nightly and weekly passes

**Date:** 2026-11-13

**Decision:** How Jarvis turns recurring observations into rules and keeps the rule set small over time.

**Context:** The capture pass writes observations and promotes explicit candidates, and the rule set grows without a review. `research/notes/personality.md` B8.3 holds the design of the nightly and weekly passes, and D-024 sets Sonnet with single-item Opus escalation; this entry records the schedule and models of the two passes as built.

**Chosen option:** `LessonsNightlyPass` groups the loose observations through `ObservationGroups` (same kind and polarity within `cluster_cosine` 0.80 and `cluster_window_days` 30, or one `error_class` within `error_class_window_days` 60), sends the groups and the principles awaiting their general wording to Sonnet medium with `config/prompts/lessons_nightly.md`, escalates each flagged item alone to Opus high, and checks every text through `SentenceCheck`. A same-rule group writes a candidate at confidence 0.5 with its evidence and counters; a principle takes its wording as an update and a `reword` revision; the writes and the promotion commit in one `pass_scope`. `PromotionPolicy` promotes an inferred candidate with at least `inferred_min_support` (3) supporting observations from `inferred_min_sessions` (2) sessions spanning `inferred_min_span_days` (3) days within `inferred_window_days` (60), at confidence 0.7, or 0.9 when an explicit observation supports it; a candidate without support for 60 days takes a `retire` stage change and an archive op. `LessonsWeeklyPass` sends the active rules with their evidence and code's flags (`violated recently`, `close to <id>`) to Sonnet medium with `config/prompts/lessons_weekly.md`, validates every decision's structure in code, checks every new text and example, and applies `reword`, `add_example`, `merge`, `split` and `retire` in one `pass_scope` that also stores the violation counts. A rule with explicit support changes only when the decision cites an explicit observation of its evidence. `RuleWriter` holds the `revise` and `promote` calls shared with the capture pass. The session caps are `lessons.nightly_budget_usd` (1.00), 11.9 times the nightly query's measured $0.08424, and `lessons.weekly_budget_usd` (2.50), 11.1 times the weekly query's measured $0.22434. A weekly reply gives each rule at most one applied decision: a later decision naming a decided rule is refused, and an escalated rule takes the escalation's answer alone. Every row the weekly writes carries `worded_version` equal to its `version`, so the nightly leaves it as it is until its next promotion. The nightly counts the observations of retired rules (an archived rule with a `retired_reason`) as covered.

**Consequences:** Recurring observations become inferred candidates each night, promoted rules take their general wording, and the weekly review rewords, adds examples, merges, splits and retires rules from evidence. This entry holds the schedule and models of the two passes in place of the nightly and weekly schedule rows of `research/notes/personality.md` B8.3. The dry run on a copy of the store found 3 groups, wrote 1 candidate and 1 principle wording, applied 2 weekly decisions and cost $0.3844 (`research/notes/r7_lessons_dry_run.md`).

**Status:** decided by the orchestrator

## D-150 mlx-audio and three Qwen3-TTS checkpoints for the speech measurement

**Date:** 2026-11-13

**Decision:** The project adds `mlx-audio` as a dependency and holds three Qwen3-TTS Base checkpoints under `models/`, for the round 7 measurement of a more expressive speech engine.

**Context:** The owner approved the install and the downloads on 2026-11-13. `research/notes/r7_fast_qwen3tts.md` gathers the variants and their cloning rule. Plan T measures memory, speed and the `stuart_bell` clone before any engine decision.

**Chosen option:** `mlx-audio==0.6.5`, the newest PyPI release, added through `uv add`. The environment keeps every existing package version; the four additions are `mlx-audio`, `transformers`, `regex` and `miniaudio`. Three repository snapshots sit under `models/`, at the revisions below, downloaded with `huggingface_hub.snapshot_download(cache_dir="models")`:

| Checkpoint | Repository | Revision |
|---|---|---|
| 1.7B Base 4-bit | `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-4bit` | `37e955a1deb861c088ae5f3a67043185f3d1a60c` |
| 1.7B Base 8-bit | `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit` | `e7dd0585652209fa0d7783659aad4e8a324de11c` |
| 0.6B Base 8-bit | `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit` | `50f45ef0047cde7e84c2ef04326acb8ada2436a7` |

Jarvis's speech engine stays Pocket TTS with `stuart_bell`; the measurement numbers and the listening files are in `research/notes/r7_tts_measure.md` and `research/voice_samples/r7_qwen/`, and the engine decision follows the owner's listening.

**Consequences:** `mlx-audio` and its three additions are installed in the project `.venv`. `models/` grows by 7.0 GB across the three snapshots (gitignored).

**Status:** decided by the orchestrator

## D-160 A second thought cuts in at the next spoken word

**Date:** 2026-11-13

**Decision:** A second thought that arrives while System 1's speech plays stops the speech at the next word, and System 1 corrects itself from there.

**Context:** System 1 writes a reply faster than the voice speaks it, so the steer path that waits for a generation to finish leaves a second thought unheard until the whole answer has played. The owner asked for the break a person makes: "...at seven, no wait, at six."

**Chosen option:** `reflection.cut_in` (true) turns the path on. `SpeechOutputPort.current_clause_progress` returns the playing clause's text and the fraction of it played; `SpeechOutput` reads it from the player's progress map, and `TextSpeechOutput` returns None because a written clause appears whole. `ReplyRunner.playing` reports speech at the speaker. `ReplyRunner.cut_at_word` reads the playing clause, takes each word as an equal share of the clause, computes the next word boundary, polls every `WORD_POLL_S` (0.01 s) up to `WORD_POLLS` (200, a 2 s runaway guard), and returns `speech_out.stop()`, whose `PlaybackCut` carries the clause and the fraction played. `PlaybackCut.heard_words` returns the words of the cut clause that played, rounded as the player rounds. `TurnController._cut_into` stops at the word, delivers the thought with a `[Context]` line from `speech_cut` that quotes the sentence and the heard words, steers the reply while it generates, and between replies interjects and sets the last `[Said aloud]` line to what played through `Responder.heard_last`. A written reply reports its clause as whole and stops at once.

**Consequences:** Speech stops mid-sentence, and the turn record and System 1's `[Said aloud]` line hold the words the owner heard. A stalled player ends the wait after 2 s and stops the audio.

**Status:** decided by the orchestrator

## D-161 Memory by voice

**Date:** 2026-11-13

**Decision:** System 1 answers "what do you know about me?", forgets, restores, corrects and unpins a memory on the owner's word, through tools over the memory stores.

**Context:** Memory holds each person's facts, preferences and episodes behind the privacy gate. The owner asked to reach them by voice.

**Chosen option:** `MemoryTools` is served to System 1 through the `extra` hook, beside `JarvisTools`. `recall_about` resolves "me" to the asking turn's person (the owner for a typed turn) and a name to the person whose `Person.name` or alias matches it casefolded, then reads `Retriever.about` and returns one line per memory, `<kind> <id>: <text>`. `forget` archives an active owner-editable memory with `attrs.forgotten = {"ts", "turn_id"}` and moves its `memory_vec` row to archived; the row stays in `memories`. `restore_memory` returns a forgotten row to active, clears the mark and sets `attrs.restored_ts`. `correct_memory` sends an `update` op as author `owner` with the corrected text and `attrs.correction = {"ts", "turn_id", "old_text"}`; the old version stays archived behind `supersedes_id`, and the successor keeps the pin. `unpin` writes `attrs.pinned` false. `Retriever.MEMORY_FILTER` leaves out every forgotten row on every path, `recall_deep` included, and `TURN_FILTER` leaves out the source turns of forgotten memories. Forget, restore, correct, unpin and off the record pass through `OwnerTurn.holds`: a typed turn, or a voice turn whose speaker runs are all the owner at band `known`. `recall_about` serves anyone behind the privacy gate: shared memories, and private ones whose subject is present at band `known`.

**Consequences:** The owner reaches memory in his own words; a forgotten memory stays restorable, and a correction keeps its earlier version. A request in another voice leaves the store as it was.

**Status:** decided by the orchestrator

## D-162 Off the record is a span of the conversation

**Date:** 2026-11-13

**Decision:** Going off the record marks the turns of the current conversation, which stay out of memory, lessons and character, and the span ends at the owner's word or the conversation's end.

**Context:** A conversation can hold material the owner wants out of every store, and a span that outlives the conversation would leave later conversations out of memory until it is switched back.

**Chosen option:** `OffRecord` holds the state, starts on the record, publishes `OffRecordChanged(on)` and logs each change; `follow` subscribes to `ConversationEnded` and switches the state off there. `TurnRecorder` stamps every turn it writes with `off_record` from the state, and `turns.off_record` (default 0) stores it. `TurnLog.on_record(conversation_id)` returns the conversation's turns with `off_record = 0`; the sleep ingest, the lessons capture pass and the character appraisal pass read it, the turn signal detector returns no signal for a flagged turn, and a conversation wholly off the record is marked ingested or captured with no content written. `recall_deep` leaves out off-record turns. The status bar shows `OFF RECORD` while the state holds. System 1 keeps hearing the conversation.

**Consequences:** The record resumes at each conversation's end, and the stored conversation keeps its turns as the record of what was said. Memory, lessons and character see the on-record turns alone.

**Status:** decided by the orchestrator

## D-163 `[Last time]` and `[Today]` open the first turn

**Date:** 2026-11-13

**Decision:** The first turn of a conversation carries `[Last time]` lines about the previous conversation and its open threads, and a `[Today]` line about the owner's talk since local midnight.

**Context:** The owner picks threads up across days and wants Jarvis to know where the last conversation ended, what stayed open and what it read since.

**Chosen option:** `DayLines.lines(conversation_id, now)` runs when the turn's earlier turns are empty. `[Last time]` states when the previous conversation ended with `TimeSense.moment`, appends its episode text whole and its `attrs.topics` once the episode exists, adds one line per open thread (`open: <text> (<when>)` for intentions, with `at <time> on <day>` for clock, `when <cue>` for cue, both joined, and `tonight` for a night question; one line per held task result), and lists the pages read since the conversation ended from the gists created after it, by title or path. `[Today]` sums the earlier conversations started since local midnight, rounds their minutes, states the owner's name, the minutes and the count, and appends the topics of their episodes in order, each once. Topics come from the episodes the sleep pass wrote. The lines enter `ContextAssembler.for_turn` after the time block.

**Consequences:** System 1 opens a conversation with where the last one stands and how the day has gone. Every later turn carries neither line.

**Status:** decided by the orchestrator

## D-164 Provenance from the sources memory records

**Date:** 2026-11-13

**Decision:** "Why do you believe that?" is answered from what memory already records: each memory or past turn that `recall_deep` finds for a claim, with its source.

**Context:** A claim comes from a conversation, a wiki page, a worker task or a heartbeat reading, and each store already records its origin. The measurement of the owner's store (`research/notes/r7_provenance_sources.md`) found 306 memory rows, 268 traceable and 38 untraceable.

**Chosen option:** The measurement classified a row as traceable when a source turn, `attrs.turn_id`, `attrs.conversation_id`, `attrs.page`, `attrs.origin`, `attrs.source_note_ids` or `attrs.evidence_refs` resolves in a copy of the store. The 34 `sleep_log` rows carried the conversation in `run_id` alone, and the four daily rollups carried the day and their episode ids. `DailyPass` now writes `evidence_refs` with its episodes' ids, and `SleepAgent` carries `conversation_id` and `t_start` into the `sleep_log` `attrs`. `Provenance.trace` runs `recall_deep` for the claim with `TRACE_K` 10 and renders one line per item: `<kind> <id>: <text> | from <source>` for a memory, with the memory text whole, and `turn <id>: <text> | from a conversation on <day>, said by <name>` for a turn. The source is the first of: the page of a gist, with the question of a worker task that read it or `read on your own` for a heartbeat reading; the worker task of `attrs.origin` with its question and `sources`; the first source turn or `attrs.turn_id`, with the conversation's day and the speaker's name; the first episode named by `attrs.evidence_refs`, with its day; `attrs.conversation_id` with `attrs.t_start`; and finally `attrs.source`, or `unknown source`. The `trace` tool publishes `TraceShown(claim, lines)` and the work page shows the latest trace.

**Consequences:** The trace reads the existing stores and adds no table. A memory with no resolvable source names the source its attrs record, and an empty result leaves System 1 to say the belief may come from general knowledge.

**Status:** decided by the orchestrator

## D-165 Night questions run as held read-only workers

**Date:** 2026-11-13

**Decision:** "Think about that overnight" stores a night question, and the quiet hours run one read-only Opus research worker for it whose result waits for the owner.

**Context:** The owner wants a question worked on between conversations and its answer kept for the morning. Worker results already support `deliver="on_ask"` holding.

**Chosen option:** `sleep_on` stores an `Intention` with `kind="night"`, `trigger="night"`, no due time and the asking turn's id; `IntentionStore.night` returns the open ones and `attach_task` closes one as done with the task that answers it. `IntentionStore.due` fires clock and both intentions, so a night question waits for the night. `NightRunner.pursue` is the daily maintenance job: it starts one worker per open night question through `WorkerPool.submit` with `kind="research"`, `effort="medium"`, `writes=[]`, `deliver="on_ask"`, `cwd=None`, the question inside `NIGHT_QUESTION` and `done_when=NIGHT_DONE`, links the question to the task, and queues the night. `NightRunner.run` is a service loop that takes each queued night, waits until every task has ended or quiet hours have ended, and has `BriefingWriter` write the briefing. The wait polls every `POLL_S` (30 s) for at most `MAX_POLLS` (2880, one day of polls). The daily tier starts the work and returns; the service loop carries the wait.

**Consequences:** Night questions run beside the conversation and their results wait for the owner. The daily tier keeps its schedule, and a task still running after `MAX_POLLS` polls (24 hours at 30 s) leaves the loop.

**Status:** decided by the orchestrator

## D-166 The morning briefing is a record of facts written by code

**Date:** 2026-11-13

**Decision:** The briefing of a day is a record of the night's facts, written by code, that System 1 offers at the first conversation of the day and speaks in its own words.

**Context:** The owner wants what Jarvis read and noticed overnight, the night questions' answers and what is due today, in a form the mind can offer at the moment that suits.

**Chosen option:** `briefings` holds one row per local day (`day`, `text`, `created_ts`, `offered_ts`, `read_ts`); `BriefingStore.put` replaces a day's row. `BriefingWriter.write` builds the text in order: `Briefing for <day>.`; one `Read <page>: <summary>` line per heartbeat tick with outcome `finding` since the previous briefing's `created_ts` (or the previous day when none exists), with the summary whole; `N more pages read with nothing new.` for the quiet ticks; one `Thought over "<said>": <speech> (task <id>)` line per night task, with the failure or running state in place of the speech; and `Due today at <time>: <text>` for each clock intention due that day. A night with nothing after the first line reads `Briefing for <day>: a quiet night with nothing new.` `Night.ready` returns `the briefing for <day> is ready and unheard` for today's unread briefing once, stamping `offered_ts`; `DayLines` renders it as `[Briefing ready]`. The `briefing` tool returns the latest briefing and stamps `read_ts`. Code writes the facts; System 1 speaks them.

**Consequences:** The briefing carries model text whole and costs no model pass of its own. A second write for the same day replaces the earlier text, and the first conversation of the day sees the offer once.

**Status:** decided by the orchestrator

## D-167 Waiting findings ride with the turn that reaches their topic

**Date:** 2026-11-13

**Decision:** A heartbeat finding below the speak-now bar, or a background thought that expires unvoiced, waits on a shelf with its topic embedding and rides with the turn whose words come close, or answers "anything on your mind?".

**Context:** The heartbeat proposes a finding through the speak gate, and a background thought expires at conversation end. Both carry material worth saying at a later moment.

**Chosen option:** `waiting_findings` stores `finding_id` (`W-`), `source` (`heartbeat` or `thought`), `source_ref`, the text whole, the vector as float32 bytes, `created_ts`, `expires_ts` and the surfaced mark. `FindingShelf.keep` embeds the text and sets the expiry from `character.decay_half_life_days.interest` (21 days). `Heartbeat` keeps a finding that is `worth_saying` and sits below `heartbeat.importance_to_speak`; `ThoughtQueue.expire` keeps an expired thought of level `background`. `FindingShelf.lines` reads the open findings, returns at once for an empty shelf, and for a shelf with findings embeds the turn's words once, keeps the findings whose cosine reaches `findings.min_cosine`, sorts them best first, keeps up to `RIDE_GUARD` (10, a runaway guard), marks them surfaced and returns `[BackgroundThought]` lines with the text whole. `waiting` returns every open finding and marks them surfaced; the `waiting_thoughts` tool serves them with their source and age. The measurement (`research/notes/r7_findings_threshold.md`) embedded 37 findings and the 249 stored user turns with words, giving 9,213 pairs: p50 0.5417, p90 0.6161, p95 0.6397 and p99 0.6815. With more than 10 findings and 100 turns, `findings.min_cosine = max(0.68, round(p99, 2))`, which the config sets at 0.68.

**Consequences:** One finding in a hundred pairs or fewer rides, at the recall floor of 0.68 or above. A finding rides once and leaves the shelf, and an unridden finding expires after 21 days.

**Status:** decided by the orchestrator

## D-168 The muted path rolls at two minutes and stamps its batch from the retained audio

**Date:** 2026-11-13

**Decision:** A muted segment rolls over every `listen.muted_window_s` (120 s) into a fresh transcription that starts `wake_back_s` before the roll, and every batch pass is stamped from the oldest audio the ring retains.

**Context:** One muted generation and its token list grow with the length of unbroken speech, and a segment longer than the 20 s ring stamped its batch tokens from the segment's start, which sits before the retained audio.

**Chosen option:** `ListenConfig.muted_window_s` is required beside `wake_back_s` and `wake_window_s`, and a validator requires `wake_back_s` below both windows. `UtteranceBuffer.first_ts` returns the wall-clock time of the oldest retained sample. `MutedNameSearch._retained` slices the ring from the later of the segment's start and `first_ts`, and the pause path stamps its batch from that start. In `feed`, a segment that reaches the window rolls: `_roll` reads the retained audio and its open silences, resets the name gate, starts a new transcription generation `wake_back_s` before the roll under the same utterance id, queues one batch pass over the window's retained audio, feeds the ring from the new start, and clips the silence bookkeeping to it. The ring keeps `wake_window_s`; a wake in the overlap is heard once.

**Consequences:** Twenty minutes of unbroken dictation runs as consecutive two-minute windows that overlap by `wake_back_s`, at the same cost per second as twenty seconds. Batch tokens carry the time of the audio they cover.

**Status:** decided by the orchestrator

## D-169 Schema version 9 carries the night, the findings and the off-the-record flag

**Date:** 2026-11-13

**Decision:** One migration adds everything plan F stores: `turns.off_record`, the night intentions, the briefings and the waiting findings.

**Context:** The night questions need an intention kind and trigger of their own and the task that answers them; the briefing and the shelf need one table each; off the record needs a flag on the turn.

**Chosen option:** Version 9 adds `turns.off_record INTEGER NOT NULL DEFAULT 0` with `ALTER TABLE`, rebuilds `intentions` with `kind IN ('say','check','night')`, `trigger IN ('clock','cue','both','night')` and `task_id TEXT`, copying every row with its rowid and recreating the `intentions_open` index, and creates `briefings` (`day` primary key, `text`, `created_ts`, `offered_ts`, `read_ts`) and `waiting_findings` (`finding_id`, `source`, `source_ref`, `text`, `vector`, `created_ts`, `expires_ts`, `surfaced_ts`, `surfaced_conversation_id`) with the index `waiting_findings_open` on `(surfaced_ts, expires_ts)`. The migrator checks every table's row count and `PRAGMA foreign_key_check` after the rebuild, as version 8 does. Version 10 adds `worker_tasks.model`.

**Consequences:** Every existing intention keeps its fields and reads `task_id` empty; a migrated turn reads `off_record` 0. The night question, the briefing and the shelf each read and write their own table. The schema stands at version 10.

**Status:** decided by the orchestrator

## D-170 A task runs one round at a time, and a round ends when every query is taken up

**Date:** 2026-11-13

**Decision:** How a worker session divides its stream into rounds, and what ends a round.

**Context:** A message can arrive while a round runs. M6 opened a session with `extra_args={"replay-user-messages": None}` and sent a second query during a tool loop. The CLI streams a string `UserMessage` carrying each query when it takes the query up. In the three mid-loop runs the second query was taken up inside the running turn, which ended with one `ResultMessage` holding both answers; in the three plain runs the second query opened its own turn, and one result followed its echo. Rule R6a fired.

**Chosen option:** `SdkSession` reads a string `UserMessage` as `PromptEcho(text)`; a `UserMessage` whose content is a list holds tool results, and the reader passes it over. `WorkerSession.run(prompt, inbox)` runs one round, keeps the pool's `inbox` as the round's inbox and returns the round's final text, its final result and every result the round produced; a second `run` while a round runs raises `RuntimeError("A round is running")`. `flush` sends each waiting message as its own `[Jarvis]` query while the round is live, and `run` calls it once the round is live, so a message that arrives while the round waits for a slot, opens its session or builds its brief joins that round after its prompt. A message that arrives after the round's result is sent by `WorkerPool._execute`'s `finally` as the next round's prompt; a message after `cancelled` or `failed` is logged and dropped. The reader counts each `PromptEcho` as one query taken up and ends the round at the result where the count of queries taken equals the count sent, so a query the CLI folds into the running turn ends the round at that turn's one result and a query the CLI runs as its own turn ends the round at that turn's result. A result or text that arrives with no round open is logged as `Task <session> streamed <kind> after its round ended` and dropped. `WorkerPool` starts every round through one `_execute`.

**Consequences:** A round carries every query the CLI took up inside it, and a folded query produces one result. The pool numbers each round from the stored record and starts the next round from that number.

**Status:** decided by the orchestrator

## D-171 Each task names its worker's model, and a relaunch resumes the task's session

**Date:** 2026-11-13

**Decision:** How a task chooses its worker's model, and how a relaunch starts the task again.

**Context:** The start of a task suits a model to the task's stakes and difficulty. M7 opened a persisted session at `model="haiku"` and `effort="low"`, then resumed it with `resume=<session_id>`, `model="sonnet"` and `effort="medium"`: the resumed session answered with the word from the first session and `model_usage` carried the new model's key. Rule R7 fired.

**Chosen option:** `claude.roles.worker` holds the default worker model. `start_task` carries `model` (`haiku`, `sonnet` or `opus`), and a task request that leaves it out runs the role's model; `worker_tasks.model` stores the model a task runs with (schema 10). `ClientFactory.options` takes `model`, and a worker session opens with the task's model. `relaunch_task` passes the new effort, model and note to `WorkerPool.relaunch`, which stops the round in flight, closes the session, keeps the record's work and starts the task again at the new effort and model with `RELAUNCH_PROMPT`; the resumed session keeps its history.

**Consequences:** System 1 and System 2 fit the worker to the task, and a relaunch keeps the task's session, its brief and its work. The stored `model` carries a task through a reload and a restart.

**Status:** decided by the orchestrator

## D-172 A worker asks with `think`, and a round that waits on an answer stays running

**Date:** 2026-11-13

**Decision:** How a worker puts a question to Jarvis, and what a round that ends with a question open becomes.

**Context:** A worker meets choices only Jarvis can settle, and its answer sometimes needs the owner's word. M3 measured that the in-process tool returns at once and the answer reaches the worker as its next message.

**Chosen option:** Each worker session carries the in-process `jarvis` server with the tool `think`, whose schema holds `question` ("One clear question, with the options you see and the one you would take."). `think` records the question in `WorkerQuestions`, publishes `WorkerNotice(kind="question")` and returns `THINK_RESULT` at once, which tells the worker to finish the parts that stand without the answer and name the open question in `detail`. `WorkerQuestions` takes the pool's `message` port at construction. System 1 answers with `answer_task`, which calls `WorkerPool.answer`; the answer reaches the task through its message port and starts the next round. An answer to a task with `writes` comes from the owner's own turn, as a message to that task does (D-173). A round that ends with a question open stores the round's answer, stays `running`, keeps its core and reaches System 1 as a task waiting on an answer, and the answer's round ends the task. Every question reaches System 1, which holds the context and asks the owner when only he knows.

**Consequences:** A question reaches System 1 as waiting on an answer, and the task keeps its core until the round that finishes it. A restored task runs as a running task, and the worker asks again when it needs to.

**Status:** decided by the orchestrator

## D-173 The owner steers a writing task

**Date:** 2026-11-13

**Decision:** Whose word changes a task that writes files.

**Context:** A task with `writes` starts from the owner's own turn (D-117). A message or a relaunch changes what that task writes.

**Chosen option:** `TaskTools.message_task` and `TaskTools.relaunch_task` read the task's record; a record with `writes` set asks `OwnerTurn.holds` for the requester's turn, and a turn that belongs to another speaker returns `Task <id> writes files, so changes to it come from <owner>'s own words; ask him.` and reaches nothing. The owner check follows the record's `writes`, a fact, on every message and relaunch. `start_task` keeps its admission check at `TaskAdmission`.

**Consequences:** A writing task takes a message or a relaunch from the owner's own turn alone. A read-only task takes a message from any turn.

**Status:** decided by the orchestrator

## D-174 Grep excludes the credential patterns, and Glob lists names freely

**Date:** 2026-11-13

**Decision:** How a session carries the credential closure into `Grep`, and what `Glob` may list.

**Context:** M1 showed that a deny rule closes `Read` and leaves `Grep` returning a denied visible file's lines. M8 measured a `PreToolUse` hook on `Grep` whose `updatedInput` adds `glob="!{**/.env,**/.env.*,.ssh/**}"`: the search returned `notes.txt` alone, with the `.env` and `.ssh/key` lines absent. Rule R8 fired.

**Chosen option:** For a `Grep` call whose targets lie inside the roots, clear the credential check and carrying any `glob` of its own, `FolderPolicyHook` returns an allow decision with `updatedInput` whose glob is the exclusion alone or the model's glob followed by the exclusion: one exclusion part per deny pattern that can lie under the search directory, a `**/` pattern as it stands and a pattern with a fixed prefix as its path relative to the search directory, joined inside `!{...}` (a single part as `!<part>`). M9 measured that the CLI splits the string on whitespace into separate `--glob` flags, and ripgrep's last matching glob decides, so the exclusion closes every denied file whatever glob the model wrote and every search it writes still runs. A `Glob` or `Grep` whose search directory lies inside a denied directory (a pattern ending in `/**`, its fixed directory before the first `*`) is denied as `<dir> is a protected credential path`. `Glob` adds its search directory as a target and passes inside the roots; a `Glob` pattern with a `..` segment or a leading `~` segment is denied. `WorkerPolicy` gives the one trusted list through `trusted()`.

**Consequences:** A `Grep` at `~` searches with the credential patterns excluded, and `Glob` lists names across the folder. `Read` stays closed to each credential path. D-223 replaces the Grep exclusion with the plain deny list.

**Status:** decided by the orchestrator

## D-175 Held results and round numbers cross a restart

**Date:** 2026-11-13

**Decision:** How a held result and a task's round number survive a reload, and how a result stops being new.

**Context:** A reload copies running tasks as `TaskRequest`, and a later round keys its result apart from an earlier round. A held result reads once and leaves the context.

**Chosen option:** `TaskRequest` carries `round`, so `close_workers` copies a running task with its round, and a restored task keeps its round number. `TaskPort` gains `get` and `release`; `WorkerPool.get` reads a task's latest record from this run's ledger or from `TaskStore`, and `WorkerPool.release` stores `held=False` for a held record from either. `TaskTools.task_result` reads `get` and, for a held record of System 1, calls `release`; a held result shows once in the context through its held line, and `ContextAssembler._finished` passes held records over. A result's delivery key carries its round (`<task_id>#<round>`), and the proposals table's delivered set keeps a delivered result delivered across restarts (D-122).

**Consequences:** A reload restarts a later round at its number. A held result reads once from the store, and a delivered result stays delivered after a restart.

**Status:** decided by the orchestrator

## D-176 Recall reads the live bands of the turn's speakers

**Date:** 2026-11-13

**Decision:** Which private memories a turn admits, and whose bands the recall reads.

**Context:** The person speaking reaches their own memories. A typed turn belongs to the owner (D-117, D-161). The owner decided that a typed turn admits the owner's own private memories, and that band `assumed` admits a private memory beside `known`.

**Chosen option:** `SpeakerRuns.bands` returns the identity band of each speaker of the latest built turn by person id, with a person's `known` run counting as `known` and the empty dict before a turn. `ContextAssembler` takes `present`, a callable returning those bands, and its `_bands(channel)` helper returns `{OWNER: "known"}` for a typed turn and `self._present()` for a spoken one, so a typed turn recalls as the owner at `known` whatever voice turn came before. `for_turn` and `_gists` use the turn's channel, and `for_task` reads the origin turn's channel, so a task started from a typed turn carries the same band. `Retriever` admits a private memory when its subject's band is `known` or `assumed`, when the turn's text names the subject, or, on a typed turn, when the subject is the owner. `recall_deep` passes each hit the same gate. A task started from the owner's words recalls with the bands of the turn that started it.

**Consequences:** A private memory joins the turn of its subject at `known` or `assumed`, and the owner's private memories join a typed turn. A guest present at `assumed` leaves the owner's private memory out.

**Status:** decided by the orchestrator

## D-177 One `TaskTools` serves System 1 and System 2

**Date:** 2026-11-13

**Decision:** How the task tools reach each self, and where their admission, owner check and result lines live.

**Context:** System 1 and System 2 each serve the task tools; one class carries the admission, the owner check and the result lines for both.

**Chosen option:** `TaskTools(tasks, admission, owner, origin, started_by, owner_label, clock)` serves `start_task`, `task_result`, `message_task`, `cancel_task` and `relaunch_task`; `started_by == "quick"` adds `answer_task`. `origin` returns a `TaskOrigin` with the conversation, the origin turn and the requester's turn. `started_by` selects the lines each self reads. `JarvisTools` takes `task_tools` and keeps `task_status`; `ReflectionTools` takes `task_tools` and keeps `pass_thought`, `tasks`, `subscribe`, `recall_deep`, `origin` and `extra`. Each self builds its own `TaskTools`: `Brain` serves `started_by="quick"` with `origin` from the responder, and `Reflector` serves `started_by="reflection"` with `origin` from `ReflectionTools`. `answer_worker` and `ask_owner` leave with their handlers.

**Consequences:** One admission, one owner check and one set of result lines serve both selves, and a change to the task tools lands in one class.

**Status:** decided by the orchestrator

## D-178 System 2 is the deep part of the brain

**Date:** 2026-11-13

**Decision:** What System 2 is for, and how it sees the system.

**Context:** System 2 reads what System 1 heard, said and did, reasons in silence and passes thoughts. The owner's prompt passage names its role.

**Chosen option:** System 2 is the deep part of Jarvis's brain: it reasons about abstract concepts and about every part of Jarvis it can see, today the quick self and the workers. It reads each message as one continuing conversation and holds the whole of it in mind. Everything it writes stays with it, and the room hears the quick self alone. It manages the workers: it reads a worker's question and System 1's answer, settles a waiting question with a thought that carries what settles it, sends a drifting worker one `message_task` that names the goal and the next step, fits a task's model and effort with `relaunch_task`, and cancels a worker beyond its reach. `config/prompts/reflect.md` opens with this role.

**Consequences:** System 2 holds the system's whole picture and steers through System 1's own tools and its own thoughts.

**Status:** decided by the orchestrator

## D-179 The cut-in sends the steer first and stops at the word inside the reply's steer

**Date:** 2026-11-13

**Decision:** Where the cut-in sends its steer, where the word boundary lives, and how the reply records a cut it makes itself.

**Context:** A second thought that arrives while System 1 writes and its speech plays reaches the reply through the reply's own steer. A correction the reply makes itself carries its own mark.

**Chosen option:** `TurnController._cut_into` builds a `WordCut` through `ReplyRunner.word_cut()`, reads `point()` and, while `Responder.generating` holds, sends the injection to `ReplyRunner.steer(injection, word)` first; `SpokenReply._cut_at_word` waits for the boundary and stops the audio inside the reply's steer, so the steered answer speaks as the reply's next utterance and the thought resolves `voiced`. With no generation running, `ReplyRunner.cut_at_word(word)` stops at the boundary and the interjection carries the `[Context]` line that `speech_cut` renders from the clause and the heard words. `WordCut` holds the boundary logic: `point()` reads `SpeechOutputPort.current_clause_progress`, counts each word of the playing clause as an equal share, and returns the clause with its words up to the next boundary, or None between clauses; `wait()` polls every `WORD_POLL_S` up to `WORD_POLLS`, returning at the boundary, when the clause changes or ends, or at the guard. `ReplyRunner.cut_at_word` calls `SpokenReply.own_stop()` before the wait, and `SpokenReply.speak` appends a stopped result with `was_stopped` false when the reply cut it through a steer or an own stop, keeping its cut. `TurnRecorder.reply` reads that result as `was_interrupted` false with `interrupted_clause_text`, `interrupted_clause_index` and `interrupted_at_fraction` set.

**Consequences:** An own cut reads as an answer Jarvis cut itself: the character pass takes its interruption signal from `was_interrupted`, and System 2 reads the turn the same way. A barge-in reads `was_interrupted` true.

**Status:** decided by the orchestrator

## D-180 Kept turns are one condition for every pass and for recall

**Date:** 2026-11-13

**Decision:** Which turns memory takes in, and where the condition for them lives.

**Context:** A forgotten memory carries the turns it came from, and an off-record turn belongs outside every pass and every recall.

**Chosen option:** `memory/kept_turns.py` `kept_turns(alias)` returns the one SQL condition on the turns table: a kept turn is spoken on the record and lies outside the source turns of every forgotten memory. `Retriever.TURN_FILTER` builds recall from it, and `TurnLog.on_record`, `since` and `answered_since` read through it; `TurnLog.withheld(turn_ids)` names the stored turns of a list that lie outside it. The `attrs.forgotten` mark on a memory reaches its `source_turn_ids`, so those turns leave every pass and `recall_deep`, and `restore` brings them back. An episode lists every turn of its conversation in `source_turn_ids`, so forgetting an episode hides that conversation and restoring it returns the turns. Live readers (the context assembler, the conversation clock, the heartbeat, time sense, the history view, `correct_speaker` and `ReflectionTools`) read the whole conversation. `Retriever.about` admits a private memory whose subject is present at band `known` or `assumed`.

**Consequences:** One condition governs every pass and recall, and a change to what memory takes in lands in `kept_turns`.

**Status:** decided by the orchestrator

## D-181 Off the record covers the asking turn, `remember` and the waiting shelf

**Date:** 2026-11-13

**Decision:** What the off-the-record span covers: the turn that asks for it, the `remember` tool and the waiting shelf.

**Context:** The turn that says "off the record" is heard before the state switches, and `remember` and a background thought can write during the span.

**Chosen option:** When `OffRecord.switch` turns the span on, `MemoryTools._off_record` calls `TurnLog.set_off_record(turn_id)` on the asking turn, so that turn leaves every pass and recall with the rest of the span. `JarvisTools._remember` returns at its start while `off_record()` holds, with a line that tells System 1 the conversation is off the record and asks it to say so in a few words; `Brain` passes `off_record` from `OffRecord.on`, and `JarvisApp` wires it. `FindingShelf.keep` takes the turn id of a background thought and, when that turn is withheld, logs `Finding from {} stays off the shelf: its turn is off the record` and stores nothing. `config/prompts/responder.md` gives System 1 the same rule.

**Consequences:** The words that ask for the span stay outside memory, and the span reaches the `remember` tool and the waiting shelf.

**Status:** decided by the orchestrator

## D-182 System 2 reads the cut line on the repair's exchange

**Date:** 2026-11-13

**Decision:** What System 2 reads about a cut that follows System 1's generation.

**Context:** `ExchangeRecorded` publishes when System 1's generation ends, before its speech plays out; a cut after that point reaches System 2 through the repair's exchange.

**Chosen option:** In `Responder.inject`, a `second_thought` injection gives the exchange the injection's lines outside `OWN_LINES`: the `[Context]` cut line passes and the `[Second thought]` line stays with System 1. System 2 reads the repair's exchange with the sentence, the words heard and the statement that the rest of that answer went unheard. On the steer path the exchange already waits for `Responder.heard` and carries the heard text.

**Consequences:** System 2 reads the words the room heard after a cut that follows the generation.

**Status:** decided by the orchestrator

## D-183 A failed on-ask task waits, and a night failure reaches the briefing

**Date:** 2026-11-13

**Decision:** Where a failed task waits, and where its failure reaches the owner.

**Context:** A night question runs as a worker that delivers `on_ask`, and its failure carries the same delivery as a finished result.

**Chosen option:** `TurnController._handle` holds every `WorkerEvent` with `deliver == "on_ask"`, whether the task finished or failed: a result or a failure the owner asked to hear later stays with the pool until he asks. `BriefingWriter` writes `Thought over "...": it failed: ...` for a failed night question, so the failure reaches the morning briefing.

**Consequences:** A night failure stays silent at night and reaches the owner in the briefing.

**Status:** decided by the orchestrator

## D-184 `recall_about` admits a present subject at band `known` or `assumed`

**Date:** 2026-11-13

**Decision:** The bands at which `recall_about` serves a private memory.

**Context:** `recall_about` answers "what do you know about me?" through `Retriever.about`, and the owner decided that band `assumed` admits a private memory beside `known` (D-176).

**Chosen option:** `Retriever.about` admits a shared memory, and a private memory whose subject is present at band `known` or `assumed`. `recall_about` serves the result lines of the asking turn's person.

**Consequences:** A subject present at `assumed` reads their private memories through `recall_about`, and a `tentative` or `unknown` band leaves them out.

**Status:** decided by the orchestrator

## D-185 Tests check deterministic code; prompt and document wording leaves the suite except the `REVIEWED` and owner-placeholder guards

**Date:** 2026-11-13

**Decision:** What the suite asserts about prompts and documents.

**Context:** Prompt and design files carry wording that changes with the owner's direction, and tests that pin their sentences fail on every reword.

**Chosen option:** Tests assert on code. Prompt and document wording leaves the suite, with the rule guards kept: `tests/personality/test_prompt_phrasing.py` (the `REVIEWED` negation list), `tests/config/test_prompts.py` (the banned internal terms in every prompt), `tests/brain/test_body_facts.py` (the deployment-name guard), `tests/personality/test_prompt_library.py` (every prompt file loads, with its `{owner}` checks) and every `"{owner}"` assertion. A wording assertion that leaves names the test covering the same behaviour.

**Consequences:** A prompt or document rewrite leaves the suite green, and each kept guard names the rule it protects.

**Status:** decided by the orchestrator

## D-186 prompt_toolkit's stdout proxy flushes at once in tests

**Date:** 2026-11-13

**Decision:** The pause prompt_toolkit's patched stdout takes between writes during the test suite.

**Context:** `LineUI.run` wraps its loop in `patch_stdout()`; prompt_toolkit's `StdoutProxy` sleeps `sleep_between_writes` (0.2 s by default) after each write while an application runs, and leaving `patch_stdout()` joins that thread.

**Chosen option:** The autouse fixture `immediate_stdout_flush` in `tests/conftest.py` patches `StdoutProxy.__init__` with `partialmethod(..., sleep_between_writes=0.0)`, so every other argument stays as its caller passes it.

**Consequences:** Every `LineUI` test and every text-mode app test flushes at once, and the assertions are unchanged.

**Status:** decided by the orchestrator

## D-187 App test waits fail after 5 s, and at once when the app task has ended

**Date:** 2026-11-13

**Decision:** The timeout of the app tests' `until` helper and its behaviour when the app task has ended.

**Context:** `until` in `tests/app/test_jarvis_app.py` sets the timeout of every app test wait, and every passing wait in the measured run ended within 1.3 s.

**Chosen option:** `until` takes `timeout: float = 5.0` and fails at once when the app task has ended. `tests/app/test_preflight.py` imports the helper and follows the same timeout.

**Consequences:** A failing app test costs at most 5 s per wait, and a closed app fails its test at once.

**Status:** decided by the orchestrator

## D-188 The log-mel parity reference is a stored array of two windows

**Date:** 2026-11-13

**Decision:** How the log-mel parity test holds the Whisper feature extractor's output.

**Context:** The parity test holds `WhisperLogMel` against the output of `transformers`' `WhisperFeatureExtractor(chunk_length=8)` on a fixed audio signal.

**Chosen option:** `tests/turns/whisper_reference.npy` holds 80 x 60 float32 values: the 40 frames around the voice onset at 3 s and the last 20 frames. The test compares the same window of `WhisperLogMel`'s output with `np.abs(window - np.load(REFERENCE)).max() < 1e-3`.

**Consequences:** The parity check runs in milliseconds, the default run keeps `transformers` out, and the stored reference comes from the extractor itself.

**Status:** decided by the orchestrator

## D-189 Old-schema sample databases and the migrated template are built once per session

**Date:** 2026-11-13

**Decision:** Where the sample databases of the migration tests are built.

**Context:** `tests/memory/samples.py` builds a version-1 or version-2 database by `executescript` in 36.8 ms and 45.0 ms, and `migrated_database` in `tests/conftest.py` is a session-built database copied per test.

**Chosen option:** `tests/memory/conftest.py` holds the session fixtures `version_1_database` and `version_2_database`; every test copies its template with `shutil.copy`. The derived builders `version_1_with_links`, `version_3`, `version_4` and `version_5` take the template as their first parameter and copy it. `samples.version_1` and `samples.version_2` stay the builders.

**Consequences:** Each sample is built once per session and copied in 0.3 ms per test, and a test opens its own copy while the template stays intact.

**Status:** decided by the orchestrator

## D-193 The live worker view

**Date:** 2026-11-13

**Decision:** The owner follows and steers a worker in a live worker view inside Jarvis.

**Context:** The owner wants to follow and steer a worker while Jarvis keeps listening and speaking; the work pane listed workers as one unselectable line each (`research/notes/audit_workers_folders.md` A5, D-126).

**Chosen option:** The work pane's `WorkerPicker` lists every worker with core, model, effort, status and its `WorkerDigest` paragraph (the end of the latest text, up to 280 characters from a word start, and the latest three step lines since; a waiting question as the paragraph); the agents table holds the mind, the reflection and the system roles. A click, a double-click or Enter opens `WorkerFeedView`, a page of the same screen: the app's input line sends to the worker there, Esc or Back returns. The view's log keeps the latest `workers.view_entries` lines.

**Consequences:** One screen and one event loop, so listening, speech and every timer run on while the view is open.

**Status:** decided by the owner

## D-194 The worker stream and its ring

**Date:** 2026-11-13

**Decision:** One stream carries each worker's work to the view, and the ring that keeps it is display state.

**Context:** The view shows every query, text block, tool call and tool result in order, from before it opened and as the worker works; the CLI streams a tool result as a user message after its call.

**Chosen option:** `ToolCall.id` and `ToolOutcome` pair each tool result with its call; `WorkerSession` reports every taken query, text block, call and result to `TaskWorker`, whose `WorkerFeed` numbers each entry per task, keeps the latest `workers.view_entries` (500) and publishes `WorkerStream`; `ResultLine` shows a result as its first six lines, each folded at 240 characters, with the count of the rest. `WorkerStep` is retired into `WorkerStream(kind="call")`. The ring is display state; the worker's context is its session. The owner's words from the view reach `WorkerPool.message`, the port `message_task` calls; they are the owner's own, which satisfies the owner rule for writing tasks.

**Consequences:** The view opens on a task mid-work and shows its kept entries, then each later entry once; the worker's context stays in its session.

**Status:** decided by the orchestrator

## D-195 Worker sessions persist where features reopen them

**Date:** 2026-11-13

**Decision:** Worker sessions keep `persist=True` where a feature reopens them, and every other role runs with `--no-session-persistence`.

**Context:** Four features read a worker session from disk: an idle reopen, a message to an earlier task, a reload restore and a relaunch.

**Chosen option:** The four features: (a) a session closed by `close_idle` after `workers.idle_close_s` reopens with `resume` on the next message (`worker_session.py:96-104`, `task_worker.py:197-213`); (b) a message to a task from an earlier run reads its `session_id` from the store (`worker_pool.py:153-163`, `task_store.py:87`); (c) a task restored after a reload resumes with `RESTART_PROMPT` (`worker_pool.py:399-421`, `task_worker.py:145-147`); (d) `relaunch_task` resumes the session at a new model and effort (`worker_pool.py:261-299`, `task_worker.py:246`). Every other role runs with `--no-session-persistence`.

**Consequences:** A worker's earlier work stays in its context across an idle close, a message from an earlier run, a reload and a relaunch.

**Status:** decided by the orchestrator

## D-196 The owner's messages to a worker

**Date:** 2026-11-13

**Decision:** The owner's words from the worker view reach the worker through the pool's `steer`, and System 2 reads one `[Task]` line for each.

**Context:** The owner steers a worker without stopping it; the worker takes the words up at its next step, and a writing task takes them as the owner's own.

**Chosen option:** `WorkerPool.steer` publishes `WorkerNotice(kind="owner_message")`, marks the running or next round of a running or finished task as the owner's, and sends `<owner> writes to you directly: <text>` through `message`, or as the answer to the task's open question through `WorkerQuestions.answer`. The owner round's end is stored held and published with `by_owner`, its questions carry `by_owner`, and the mark clears when the round ends. A queued task's first round stays Jarvis's. `TaskRouting` logs the owner's message as a `[Task]` line and starts no pass. Each round starts with `held` set to false (`WorkerPool._execute`, the `running` change), so a result held from an earlier round leaves the held list when the task runs again.

**Consequences:** The owner round's result reaches System 1 as a held result it mentions when the owner asks. The owner's work with a worker wakes no self: its questions show in the worker view for the owner to answer, and its result on a System 2 task starts no pass. Every other round of the task comes back as Jarvis's results do. The worker keeps running.

**Status:** decided by the orchestrator

## D-200 One reply state on each side of the responder port

**Date:** 2026-11-13

**Decision:** How one System 1 reply is held, in the brain and in the turns, with the port between them as it stands (plan H question 1).

**Context:** `turns/` reaches System 1 through `ResponderPort` (`contracts/ports/responder_port.py`), and `CommitSequence`, `Interjection`, `ReplyRunner` and the turn tests drive it through `FakeResponder`. A generation spans the early reply, the five per-reply fields of `Responder` and the speech of `SpokenReply`.

**Chosen option:** In `brain/`, one `Reply` (`brain/reply.py`) per generation holds its exchange, conversation, state (`early`, `live`, `withdrawn`), heard words, audio end, queue, hold, speech, thoughts, task, `generating`, `steers` and `cut`; `adopt` moves `early` to `live` and resolves the hold true, `withdraw` moves `early` to `withdrawn` and resolves it false, `drop_units` drains the queue, and `deferred` (`state != "live"`) keeps the said lines of an early or withdrawn reply out of the conversation's lines. `Responder` holds `_early` (the unadopted early reply), `_draining` (the adopted early reply `mind` drains) and `_running` (the reply whose query streams), and a deque of `SaidLine` records (`brain/said_line.py`): each `[Said aloud]` line a cut query wrote, with its exchange, index, position and text; `heard` sets the oldest through `set_heard` and releases its exchange, `heard_last` sets the latest. `generating` is true while a reply runs whose `generating` holds and `self._early is None`, today's value in every case, a live reply streaming while a newer early reply waits for the lock included. In `turns/`, `SpokenReply` holds its segment as one named state (`waiting`, `speaking`, `ending`) beside `_steering` and `_cut_pending`, and one `resolve(resolved, turn_id)` reports the fates of its steered thoughts for `CommitSequence` and `Interjection`. Both halves drain with `drop_answer_units` (`turns/answer_queue.py`). `ResponderPort` and `FakeResponder` stay as they are.

**Consequences:** A change to early replies, steering or the heard text touches `Reply`, `SaidLine` or `Responder`; a change to the speech of a steered reply touches `SpokenReply`. A merge of the two halves behind one port is open to a later round, with the turn tests moving with the port.

**Status:** decided by the orchestrator

## D-201 Builders and a lifecycle compose the application

**Date:** 2026-11-13

**Decision:** Where the components of a run are built and where their start, reload and shutdown order lives.

**Context:** One `JarvisApp.run` built and ran every component, with lambdas over names bound later and a private import of `sleep/maintenance_jobs.py`.

**Chosen option:** `JarvisApp.run` builds one `AppParts` (`app/app_parts.py`; one attribute per component, set by its builder, a read before its builder ran raising `AttributeError`) and calls, in order, `CoreBuilder.build`, then inside a `try` `CoreBuilder.open`, `WorkerBuilder.build`, `MindBuilder.build`, `VoiceBuilder.build`, `VoiceBuilder.controller`, `MaintenanceBuilder.build`, `AppLifecycle.start` and `AppLifecycle.wait`, with `AppLifecycle.close` in its `finally`. Each builder holds the construction of its concern in today's order; every wiring lambda reads a later part from the parts at call time. `AppLifecycle` (`app/app_lifecycle.py`) owns start, wait and close, the run's flags, the reload state and `WORKER_GRACE_S`, `MAINTENANCE_TIMEOUT_S` and `RELOAD_CODE`; `jarvis_app.py` re-exports `RELOAD_CODE` for `cli.py`. `maintenance_jobs.attempt` is public, read by `MaintenanceBuilder`, `AppLifecycle` and `MaintenanceRunner`. `jarvis_app.py` holds 129 lines.

**Consequences:** Adding a component touches the one builder of its concern, and the startup rounds, the declare order and the shutdown order keep the registration order. `tests/app` holds one test file per builder, `test_app_parts.py`, and three characterization tests of the close order, the background tasks and the voice startup rounds.

**Status:** decided by the orchestrator

## D-202 `OneShot`, `OpusEscalation` and `PassCost`

**Date:** 2026-11-13

**Decision:** How a one-shot maintenance pass asks Claude, escalates to Opus and sums its cost.

**Context:** Eleven `ask_once` sites in `sleep/`, `character/` and `lessons/` repeated the call with its prompt file, folder, budget and effort followed by the parse; the two lessons passes each held one Opus escalation body and one cost sum.

**Chosen option:** `OneShot(gateway, role, system_prompt: Callable[[], Path], cwd, max_budget_usd, effort)` (`sdk/one_shot.py`) calls `system_prompt` at each `ask` and `text`, so the prompt file renders at each ask, and runs one `ClaudeGateway.ask_once`; `ask` parses the reply with `JsonReply.parse`, which raises `ValueError` for a reply holding no valid object. A site with a fixed role, prompt and folder builds one in its constructor (`DailyPass`, `AppraisePass`, `PortraitPass`, `TasteDuel`, `ProbeSuite`'s judge, `CapturePass`, `LessonsNightlyPass`, `LessonsWeeklyPass`); `GistWriter` and `SentenceCheck` take role, effort and prompt per call, render once per call and build a `OneShot` at the call. Every `ask_once` site of `sleep/`, `character/` and `lessons/` asks through it except `probe_suite._answer`, which keeps `gateway.open` for its multi-ask session. Each site keeps its own `except` and log line. `OpusEscalation(escalate, label, period)` (`lessons/opus_escalation.py`) sends one flagged item to Opus for the nightly pass (`nightly`, `night`) and the weekly pass (`weekly`, `week`), with each log line word for word as before; a `RuntimeError` refusal stops the pass's remaining escalations, any other failure leaves the item for the next period, and with `escalate` None every item waits. `PassCost` (`lessons/pass_cost.py`) sums a pass's costs: the total is None until a cost arrives, and an added None leaves it as it is.

**Consequences:** The call shape, the parse and the escalation path each exist once; a new one-shot pass builds one `OneShot`. `ClaudeGateway.ask_once` stays the gateway's one-turn session, which `OneShot` calls.

**Status:** decided by the orchestrator

## D-203 `RuleAttrs` and the weekly decision writer

**Date:** 2026-11-13

**Decision:** How the lessons passes read and write rule attributes, and where the weekly pass writes its decisions.

**Context:** Rule attributes were read by key at about 117 sites across seven files of `lessons/`, and `LessonsWeeklyPass._write` held one 285-line branch per decision op.

**Chosen option:** `RuleAttrs` (`lessons/rule_attrs.py`) is a pydantic model with one typed field per stored key, in the order `_candidate_attrs` writes them, plus `worded_version`, `principle_id`, `relation`, `conversation_id` and `forgotten`, and `extra="allow"` for any other key; `of(memory)` reads `memory.attrs`, `about_text` and `scope_text` give the subject and the scope. A stored rule reads through `RuleAttrs`: a key the rule lacks reads as the field's default, a stored `principle_id` of null resolves to the rule's id, and a value of the wrong type raises `ValidationError`, which fails that pass. The 91 lessons memories of the database on 2026-11-13 round-trip through `RuleAttrs.stored()` byte for byte. `stored()` keeps the stored key order through a recorded order of the given keys (a wrap validator records it, since pydantic dumps in field order) and appends the fields assigned later in field order. Reads stay by key on note memories in `lessons_consolidator.py` and on reads whose default is a field of the memory (`quote` in the nightly and weekly passes, `first_seen_ts` and `last_support_ts` in `rule_decision_writer.py`). `RuleDecisionWriter` (`lessons/rule_decision_writer.py`) writes each weekly decision op in its own method: `reword` (for `reword` and `add_example`), `merge`, `split` and `retire`, dispatched by `write`.

**Consequences:** A new rule attribute is one field of `RuleAttrs`, and a change to one kind of weekly decision touches one method. A key missing from a malformed stored rule reads as the field's default.

**Status:** decided by the orchestrator

## D-204 Control events stay; telemetry drops its oldest

**Date:** 2026-11-13

**Decision:** What a full bus subscription drops.

**Context:** One subscription of the turn controller carries `VadFrame` at about 31 per second beside a typed line, a task result, a thought and a speech start, on the bus default bound of 256.

**Chosen option:** `Event` carries `lossy: ClassVar[bool] = False`; `VadFrame`, `PartialTranscript`, `HumanState` and `WorkerStream` set it true. `Subscription` holds one ordered deque with a count of held lossy events. At the bound, a new event replaces the oldest held lossy event, a lossy event meeting a store of control events drops, and a control event meeting a store of control events is held past the bound; the drop warns once per minute with `Subscription to {} is full; dropping oldest events`, the held control event once per minute with `Subscription to {} holds {} events past its bound of {}`. Iteration yields in arrival order. The tests' non-blocking reads go through the helper `tests/fakes/held_events.py` `take_held`, which `tests/bus/test_subscription.py` checks against the class.

**Consequences:** A typed line, a task result, a thought or a speech start reaches its subscriber however busy the loop is, and the publish order of every subscription holds.

**Status:** decided by the owner

## D-205 One embedding per text: the embedder's memo

**Date:** 2026-11-13

**Decision:** How often one text runs the embedding model.

**Context:** One user turn embedded its text as a query in `Retriever.recall`, `Retriever.gists`, `RelevanceFloor.matching` and `CharacterBlock.for_turn`, and as a document in `TurnLog.append`; nomic-embed-text gives a query and a document of one text two different vectors.

**Chosen option:** `Embedder` holds a memo of the latest `MEMO_SIZE` (512) prefixed texts (`search_query: ...` or `search_document: ...`) on the event loop's thread, least recent first out, with read-only vectors (`setflags(write=False)`). `query` returns the stored vector when present; `documents` embeds its missing texts in one batch and returns the rows in the order of its texts. `CharacterBlock` reads trait vectors through `Embedder.documents`.

**Consequences:** A text embedded twice within the latest 512 texts runs the model once, and the trait vectors share the one memo. A vector `query` returns is read-only, and `documents` returns a fresh stacked array; every caller reads its vectors as given.

**Status:** decided by the orchestrator

## D-206 The conversation read once

**Date:** 2026-11-13

**Decision:** How often a turn reads its conversation's turns from SQLite.

**Context:** `ContextAssembler.for_turn`, `correct_speaker`, the conversation clock and the reflection tools each selected the conversation's turns.

**Chosen option:** `TurnLog` holds the latest conversation read or written while no pass transaction is open (`Database.in_transaction`), serves a copy of it, and `append` inserts the turn at `bisect_right` on `t_start`. `conversation` is served from memory; `on_record` keeps its select, since kept turns also leave out the sources of forgotten memories, so `TurnSignalDetector` reads the database once per user turn. The cache holds each turn as its row reads back. `reassign`, `correct_persons` and `set_off_record` clear the cache after their write; `MemoryStore.pass_scope` clears it on exit, on commit and on rollback, through `TurnLog.forget_cached()`.

**Consequences:** A turn reads its conversation from SQLite once, and a read inside a pass transaction goes to the database.

**Status:** decided by the orchestrator

## D-207 Each `[Said aloud]` line built once

**Date:** 2026-11-13

**Decision:** How `ContextAssembler.for_turn` builds the `[Said aloud]` lines of the earlier assistant turns (plan H question 3).

**Context:** Every turn's context carries one `[Said aloud]` line for every earlier assistant turn, while System 1's session already holds those replies.

**Chosen option:** `ContextAssembler` holds the lines of the current conversation keyed by assistant turn id; `_said_aloud(conversation_id, earlier)` resets them when the conversation changes, builds the line of each turn it lacks once, and returns the lines in the order of `earlier`. The prompt text is identical.

**Consequences:** Building the turn context costs the same on turn 5 and turn 500; the bytes sent grow with the conversation. Sending only the lines the session lacks is the owner's open choice, recorded in `docs/BACKLOG.md`.

**Status:** decided by the orchestrator

## D-208 The owner's words while System 1 thinks

**Date:** 2026-11-13

**Decision:** What happens to speech that starts while Jarvis holds the turn and nothing plays (the orchestrator's answer 4 to plan H).

**Context:** The backchannel guard decided by a list of acknowledgement words; System 1 judges words in any language.

**Chosen option:** `BackchannelGuard(config)` keeps the timing and the latest partial text. Speech that starts while Jarvis holds the turn and nothing plays is `complete` once it stopped within `turns.backchannel_ms` (800) and `backchannel_settle_ms` (500) passed, and `speech` once it runs `backchannel_ms`. While the responder generates, complete words steer the reply through `ReplyRunner.steer` as an `Injection(kind="owner_words")` holding the owner's `[Person]` line (`signals/thought_lines.py` `owner_words`), and are written as the owner's user turn through `TurnRecorder.heard_user`, whose id the injection carries; the utterance is dropped. `responder.md` states that words the owner says while System 1 thinks arrive as the owner's speech line and that System 1 judges whether they change its reply. System 1 judges them in any language. A sound whose transcript is empty leaves the turn with Jarvis. The guard keeps the corrected text of the latest partial transcript. The steer runs as a task outside the controller's lock, as a second thought's does; once System 1 takes it, the utterance is dropped and the words are written as the owner's turn under the lock. When `steer` returns false, complete words take the barge-in or utterance path, and speech past `backchannel_ms` takes the barge-in path. The key barge-in and the playback barge-in stay.

**Consequences:** In the owner's hands-on test, a short "stop" while System 1 thinks reaches System 1 as words, and System 1 decides; "mhm" leaves the reply as it is when System 1 judges so. The words are attributed to the owner.

**Status:** decided by the owner

## D-209 The appraisal judges playing along

**Date:** 2026-11-13

**Decision:** Which model judges whether the owner plays along with a joke.

**Context:** A Haiku query picked its candidates by the `engaged_followup` signal, which `TurnSignalDetector` computed from word counts and an embedding cosine.

**Chosen option:** The Sonnet appraisal judges playing along in the same query that appraises the conversation, so its prompt shows an attempt the owner played along with as unlabelled or `neutral`; the attempt becomes `landed` when the batch names it. `personality_appraise.md` holds a "Playing along" section, and `AppraisalBatch` carries `plays_along: list[str]`; `AppraisePass` labels `landed` each listed assistant turn of the conversation whose attempt is unlabelled or `neutral` and has a later user turn, once each, and logs `Plays along in {}: {} attempts`. The Haiku plays-along query, its prompt `personality_plays_along.md` and `PlaysAlongBatch` left. `TurnSignalDetector(bus, turns, personality)` keeps `interruption` and the humour labels and embeds nothing. Stored `engaged_followup` signals stay readable: the `TurnSignal` record's literal, the schema's check and `SIGNAL_SOURCE["engaged_followup"]` in `appraise_pass.py` keep them.

**Consequences:** One appraisal query per conversation, under role `personality`; the judgement of playing along reads the whole conversation.

**Status:** decided by the owner

## D-210 The summary check reads the SDK's error flag

**Date:** 2026-11-13

**Decision:** When a handover summary is unusable.

**Context:** `ConversationSummarizer` matched a JSON error payload in the reply's text with a regular expression.

**Chosen option:** `ConversationSummarizer.summarize` raises `ValueError` ("The reply is an error or empty.") when `RunResult.is_error` holds or the text is empty, and keeps any other text as the summary.

**Consequences:** The SDK's flag decides an error, and a clean result's text is the summary whatever it says.

**Status:** decided by the owner

## D-211 The lexicon without fillers; the `words` config gone

**Date:** 2026-11-13

**Decision:** Which rules the lexicon matcher and the alias guard keep, and where word lists live in the configuration.

**Context:** The filler list of `words.filler` broke matcher windows and refused aliases, and `words.acknowledgment` fed the backchannel guard (D-208).

**Chosen option:** The filler rules leave the matcher and the alias guard: `LexiconMatcher(config, ordinary)` and `AliasGuard(config, ordinary)` work from spelling, sound and the ordinary-word list. The `words` config block, `config/words_config.py` and `WordsConfig` are gone.

**Consequences:** "uh Jervis" passes the remaining alias rules and can become an alias; "um" is refused as shorter than 3 letters. A `words` block left in an override file is ignored by pydantic.

**Status:** decided by the owner

## D-212 The app tests patch the builder modules

**Date:** 2026-11-13

**Decision:** Which module the app tests patch once the builders construct the components (plan H question 2).

**Context:** `tests/app/test_jarvis_app.py` and `tests/app/test_listening_wiring.py` patched names on `jarvis.app.jarvis_app`.

**Chosen option:** Each `monkeypatch.setattr` names the module that constructs the class: `core_builder` (`EventBus`, `Embedder`, `ClaudeGateway`), `mind_builder` (`Brain`, `VisionService`, and `mind_builder.PlaceBook` for `survey_if_empty`), `voice_builder` (`TerminalUI`, `SpeechInput`, `SpeechOutput`, `SmartTurnModel`, `TurnController`), `maintenance_builder` (`MaintenanceRunner`) and `app_lifecycle` (`WORKER_GRACE_S`, `VisionModelFiles`, `ReloadPreflight`). Every assertion stays word for word. A test that checks one builder alone sits in that builder's test file (`test_worker_builder.py`, `test_maintenance_builder.py`).

**Consequences:** The app tests pin the behaviour of the whole run through `JarvisApp.run` with today's assertions, and a patch target follows the class to its builder.

**Status:** decided by the orchestrator

## D-220 One builder of the shared layers

**Date:** 2026-11-13

**Decision:** How the sessions receive what they share.

**Context:** System 1's session prompt, System 2's learned part and every worker's system prompt carry the enclave, the learned core and the memory map.

**Chosen option:** `CoreLayers` (`brain/core_layers.py`) returns the enclave (the constitution sections of `core.md`) and the learned parts (`[Core]`, `[Index]`) per audience; `ContextAssembler` builds System 1's session prompt, System 2's learned part and every worker's system prompt from it.

**Consequences:** The three selves read the same layers; the split between principles and facts lives in `CoreLayers.learned`.

**Status:** decided by the owner

## D-221 System 2 holds the principles and judges the facts

**Date:** 2026-11-13

**Decision:** What System 2's prompt carries and how it meets what Jarvis believes.

**Context:** D-089 gave System 2 every core memory and the index.

**Chosen option:** System 2's prompt carries the enclave, the learned principles (core memories of kind `preference` and `lesson`) as `[Core]`, and its calibration parts. It meets a learned fact (a core memory of kind `fact` or `anticipation`) when System 1 says it or acts on it in the room, in the `[Said aloud]` and `[Action]` lines, and meets other memories in the `[Memory]` lines that come up for a turn; `recall_deep` checks any fact. The learned facts and the index stay with System 1 and the workers (owner's decision, 2026-11-13).

**Consequences:** System 2 meets a wrong fact at the moment it matters, when the quick self says it or acts on it, weighs it by evidence and passes a correction with that evidence. The split rides on the memory's kind; the schema stays at its version.

**Status:** decided by the owner

## D-222 Workers carry the enclave, the core, the index and `recall_deep`

**Date:** 2026-11-13

**Decision:** What a worker's system prompt, brief and session carry.

**Context:** A worker is Jarvis's hands, and its prompt holds its role text and its task's check list.

**Chosen option:** A worker's system prompt holds the enclave, `worker.md`, the kind's check list, "## Where I live", the whole learned core, the index, the wiki-answer principles outside the core and the time; its brief's recall leaves out the core; its session serves `recall_deep` with the bands of the turn that started the task (`TaskContext.present`) and the task's question as the words of the request. The voice section with `taste_writing` traits leaves the worker prompt.

**Consequences:** What Jarvis has learned reaches its hands; a worker started from the owner's turn recalls his private memories, as its brief does (D-176).

**Status:** decided by the orchestrator

## D-223 The folder policy keeps the plain deny list

**Date:** 2026-11-13

**Decision:** How `FolderPolicyHook` treats a `Grep` call.

**Context:** M1 (`research/notes/r7_hands_measure.md`) shows `Grep` returning the lines of a denied file inside the searched folder.

**Chosen option:** `FolderPolicyHook` denies every target matching a deny pattern and bounds every target to the roots; `Grep` runs as the model wrote it.

**Consequences:** The enclave's credentials sentence (D-224) and the denied `Read` carry the closure of credential contents; question 2 of `docs/PLAN_R7_X_CORE.md` records the risk.

**Status:** decided by the orchestrator

## D-224 The enclave closes credentials

**Date:** 2026-11-13

**Decision:** Where the credentials boundary is stated.

**Context:** `core.md` holds the enclave in the owner's voice, and its Boundaries section lists what Jarvis reads.

**Chosen option:** `core.md` Boundaries holds "Credentials, keys and shell configuration stay closed to me and to every task I start."

**Consequences:** System 1, System 2 and every worker read it in their constitution.

**Status:** decided by the orchestrator

## D-230 Test copies of the database open with an in-memory journal

**Date:** 2026-11-13

**Decision:** The journal mode of the database each test copies from the migrated template.

**Context:** Six alternating runs of `uv run pytest -q -p no:cacheprovider tests/memory tests/sleep tests/lessons tests/people` gave a mean of 18.03 s for the runs without the pragma and 15.38 s for the runs with it, 14.7 % lower.

**Chosen option:** `PRAGMAS` in `tests/db_template.py` carries `PRAGMA journal_mode = MEMORY;`, so each connection opened through `preopened` holds its journal in memory. `tests/memory/test_database.py::test_open_sets_wal_foreign_keys_and_sqlite_vec` opens its own database with the production pragmas.

**Consequences:** The four measured directories run 14.7 % faster, and one test pins the production pragmas on a database opened the production way.

**Status:** decided by the orchestrator

## D-231 The suite runs on two workers

**Date:** 2026-11-13

**Decision:** Whether `pytest-xdist` workers join `addopts` in `pyproject.toml`.

**Context:** The quiet serial suite of 3257 tests took 54.33 s at load average 1.66. Three `-n 2` runs in a quiet window were green at 33.65 s, 33.50 s and 33.90 s. The numbers are in `research/notes/r7_tests_g.md`.

**Chosen option:** `addopts` holds the three marker deselections (`models`, `sdk` and `perf`) and `-n 2`, so `uv run pytest -q` runs on two workers. A targeted run of a few files adds `-n 0` and runs in one process.

**Consequences:** A full run takes about 34 s on a quiet machine and counts as one heavy process under the three-process rule.

**Status:** decided by the orchestrator; `-n 2` set on the owner's word

## D-232 App-level tests pin the app's wiring; component behaviour lives in component tests

**Date:** 2026-11-13

**Decision:** What the tests that start `JarvisApp.run` pin, and where the behaviour of each component is tested.

**Context:** `JarvisApp.run` (`src/jarvis/app/jarvis_app.py:107`) builds one `AppParts` through `CoreBuilder`, `WorkerBuilder`, `MindBuilder`, `VoiceBuilder` and `MaintenanceBuilder`, then runs `AppLifecycle.start`, `wait` and `close`. The app-level tests patch the builder modules (D-212).

**Chosen option:** `tests/app/test_jarvis_app.py`, `tests/app/test_listening_wiring.py` and `tests/app/test_preflight.py::test_every_path_a_fake_run_creates_is_a_write_location` start the whole app and pin its wiring: the builder that constructs each component, the three startup rounds and the close order, the lexicon shared by speech input and the brain, the maintenance tiers the runner gets, the reload file the next start resumes, and the write locations a run creates. Each builder and the lifecycle carry their own tests (`tests/app/test_core_builder.py`, `test_worker_builder.py`, `test_mind_builder.py`, `test_voice_builder.py`, `test_maintenance_builder.py`, `test_app_lifecycle.py`, `test_app_parts.py`), and each component's behaviour is tested beside the component.

**Consequences:** A wiring change is checked through one run of the whole app, and a component's behaviour through the component's own tests.

**Status:** decided by the orchestrator

## D-233 Every test has a time limit

**Date:** 2026-11-13

**Decision:** How a hanging test ends.

**Chosen option:** `pytest-timeout` 2.4.0 with `timeout = 60` in `[tool.pytest.ini_options]`; `tests/conftest.py` gives tests marked `models`, `sdk` or `perf` 600 s through `pytest_collection_modifyitems`; a test past its limit fails with its stack and the run continues.

**Alternatives considered:**
1. An autouse fixture wrapping each async test in `asyncio.wait_for`, which covers async tests only.
2. A limit per test, which gives each new test its own.

**Reason:** The longest wait a test carries is 30 s (`tests/app/test_jarvis_app.py`), and 60 s bounds every run.

**Status:** decided by the orchestrator

## D-234 The appraisal prompts name the owner's agency `owner`

**Date:** 2026-11-13

**Decision:** How the prompts name the owner's agency.

**Chosen option:** `personality_appraise.md` and `heartbeat_wiki.md` offer `owner`; `AppraisalDraft` holds it as `denis`, the value `memory/schema.sql` stores in `appraisals.agency`.

**Alternatives considered:**
1. A migration renaming the stored value (backlog item 28).

**Reason:** Prompts carry `{owner}` and invented names only.

**Status:** decided by the orchestrator

## D-240 Worker transcripts persist

**Date:** 2026-11-14

**Decision:** How a persisted worker session keeps its transcript.

**Chosen option:** `ClientFactory.options` builds the session environment with `CLAUDE_CODE_DISABLE_ATTACHMENTS=1` and `ENABLE_CLAUDEAI_MCP_SERVERS=false`. A session without `persist` also carries `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`; a persisted session writes its transcript under `~/.claude/projects/`, and `resume` reads it. M0 (`research/notes/r7_n1_session_probe.md`) ran two variants, each opening a
Haiku session and resuming it: with the variable, the transcript list is empty and the resume reads
`No conversation found with session ID`; with the variable unset, the transcript file appears and
the resume answers `Apple.`

**Alternatives considered:**
1. `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` on every session, where a resume answers `No conversation found`.
2. The fresh-session fallback as the sole answer to a closed session.

**Reason:** The two runs differ in the variable alone, and the resume follows the transcript's presence.

**Status:** decided by the orchestrator

## D-241 A worker session that fails to reopen gives way to a fresh one

**Date:** 2026-11-14

**Decision:** How a task continues when its session has closed.

**Chosen option:** `WorkerSession.open()` raises `SessionLostError` (its own module, carrying `session_id`) when a session that ran before fails to resume, with the CLI's failure as `__cause__`; a usage pause raises `UsagePausedError`. `TaskWorker.run` catches `SessionLostError`, builds a fresh `WorkerSession` with the same options and a new id, and sends `FRESH_PROMPT`: the brief, the task's latest speech and detail whole, and the round's message. Every returned record carries the session's `session_id` and its working folder as `cwd`, and the pool stores both.

**Alternatives considered:**
1. Retrying the resume.
2. Matching `No conversation found` in code.

**Reason:** The fallback keys on the open of a session that ran before, and the CLI's error wording varies.

**Status:** decided by the orchestrator

## D-242 The turn text of a cut utterance ends in "…"

**Date:** 2026-11-14

**Decision:** Where the transcript shows that speech was cut.

**Chosen option:** `turns/turn_recorder.py` holds `CUT_MARK = "…"`, and `reply` joins each spoken result through `_marked`, which appends the mark when playback cut that result. A steered turn reads `The paper is from… Actually, it is from 2019.` The mark lives in `TurnRecord.text`, which the transcript, the line UI, history replay and memory read.

**Alternatives considered:**
1. A mark added at display time, where a steered record holds no cut position.

**Reason:** The recorder writes the one text every reader shares.

**Status:** decided by the orchestrator

## D-243 Write access mid-task through `relaunch_task(writes)`

**Date:** 2026-11-14

**Decision:** How a read-only worker gains write access to a folder.

**Chosen option:** `relaunch_task` takes `writes`, a list of absolute folders. System 1 grants access to a task it started from the owner's own turn: `TaskTools` checks `started_by == "quick"` and `OwnerTurn.holds(origin_turn_id)`, passes the union of the task's folders and the requested ones through `TaskAdmission.admit`, and calls `TaskPort.relaunch(..., writes)`. `WorkerPool.relaunch` stores the folders, formats `RELAUNCH_PROMPT` with `You may now change files inside <folders>.` when the grant widens them, and the same session resumes with the write tools. A task System 2 started or a guest's turn keeps its read-only folders. `THINK_DESCRIPTION` asks a worker that needs write access to name the folder and the reason; `deliver="on_ask"` keeps a result until the owner asks.

**Alternatives considered:**
1. Granting the folder inside the worker session.
2. Replacing the task's write folders with the requested ones.

**Reason:** System 1 judges what the owner's words for the task meant; code checks who started the task and where the folders lie.

**Status:** decided by the orchestrator

## D-244 `off_record(earlier)` takes the turn before

**Date:** 2026-11-14

**Decision:** How "forget what I just said" reaches the turn before the request.

**Chosen option:** `off_record` takes an optional `earlier`. When the switch turns off the record, it marks the asking turn and, with `earlier`, the person's turn before it and Jarvis's reply to it, through `TurnLog.recent(2, before_ts=turn.t_start)` restricted to the same conversation. The reply line names the earlier turn, and `responder.md` tells System 1 to use it when someone asks to forget what they just said.

**Alternatives considered:**
1. Marking every earlier turn of the conversation.

**Reason:** The request covers what was just said.

**Status:** decided by the orchestrator

## D-245 Wikis are found by a bounded walk of the root

**Date:** 2026-11-14

**Decision:** How Jarvis finds the wikis under its root folder.

**Chosen option:** `PathsConfig` holds `paths.wiki_dir` as the root folder. `WikiList` finds a wiki as a folder whose `wiki` subfolder holds `concepts` or `sources`, at any depth to `heartbeat.walk_depth` (6), with a wiki inside another belonging to the outer one. `FolderWalk` lists folder names breadth first, skips names starting with "." and the names in `SKIPPED`, follows each real path once, passes over a folder that fails to list, and logs and ends at 50,000 folders. The list lives in kv under `heartbeat.wikis` with its time, refreshes daily, and each new wiki is remembered as a place. The readers call `WikiList.current()`.

**Alternatives considered:**
1. Configured sections in `paths`.
2. Picking wikis back out of the `places` table by matching words.

**Reason:** M1 (`research/notes/r7_n1_walk.md`) walked the home folder in 0.6 s, found both research wikis and two more, and stayed below the guard.

**Status:** decided by the orchestrator

## D-246 `WikiReader` reads any file under the root

**Date:** 2026-11-14

**Decision:** What a page's section means and which files the reader takes.

**Chosen option:** `WikiReader(wiki_dir, wikis)` takes a callable and reads it at each call. `read()` and `digest()` take any file whose real path lies inside the root's real path; a page's `section` is the longest wiki folder that contains it, `""` outside every wiki. A PDF reads with empty text and the digest of its bytes; every text file opens with mode `"r"`. `WikiTopics` takes the same callable, and a page's topic comes from the wiki it lies in. `level` stays `concept`, `source` or `other` by the page's path.

**Alternatives considered:**
1. Reading page files only, with `ValueError` outside a wiki.

**Reason:** Curiosity reads notes and papers under the root, and the wiki layout decides the level.

**Status:** decided by the orchestrator

## D-247 Curiosity reads documents and wiki pages on direction

**Date:** 2026-11-14

**Decision:** What the heartbeat reads in a quiet moment.

**Chosen option:** `DocumentPicker` lists documents (`.md`, `.txt`, `.rst`, `.tex`, `.pdf`, `README*`) under the root through a cached `FolderWalk` listing, passes over a file read since its last change, and picks: undirected, the files changed within `heartbeat.document_days` (14) outside every wiki, ranked by the cosine of the path with the owner's last 20 user turns plus freshness; a folder subject reads inside that folder, wiki pages included; any other subject ranks the whole root by cosine with the topic. `Curiosity` holds the seeded draw at `heartbeat.document_share` (0.5) between documents and wiki pages, follows the newest open curiosity intention first, and returns none while `ReadingSwitch.paused` holds. `direct_curiosity(subject)` stores an open intention of kind `curiosity`; `drop_intention` ends it. `pause_reading(on)` sets the switch for the run, on the owner's own turn. A document read yields its finding, prediction, appraisal and shelf entry; its gist draft is dropped by the light pass, and document gists wait in the backlog (Q4).

**Alternatives considered:**
1. Picking documents by name patterns and recency alone.
2. Persisting the pause across a restart.

**Reason:** The owner's talk and the file's change decide what is worth reading now; the pause belongs to the run, so the UI's first frame states it.

**Status:** decided by the orchestrator

## D-248 Schema version 11: the `curiosity` intention

**Date:** 2026-11-14

**Decision:** Where a directed subject is stored.

**Chosen option:** `SCHEMA_VERSION = 11`. `intentions.kind` holds `say`, `check`, `night` or `curiosity`, and `intentions.trigger` holds `clock`, `cue`, `both`, `night` or `curiosity`. The migrator rebuilds `intentions` from `INTENTIONS_V11` for a version-1 to version-10 database, keeping every row and rowid, and `IntentionStore.curiosity()` returns the open curiosity intentions, newest first.

**Alternatives considered:**
1. A separate `curiosity` table.
2. A nullable subject column on the existing kinds.

**Reason:** A direction reads back through `list_intentions` and ends with `drop_intention`, like every other thing Jarvis holds.

**Status:** decided by the orchestrator

## D-249 `heartbeat.parallel` reads per tick

**Date:** 2026-11-14

**Decision:** How many reads one heartbeat tick runs.

**Chosen option:** `HeartbeatConfig.parallel` (`PositiveInt`, 1 in the shipped file). `Heartbeat.step` asks `Curiosity.next_reads(parallel)` for up to that many distinct pages and runs their ticks together with `asyncio.gather`, each read in its own session.

**Alternatives considered:**
1. One read per tick, with the interval carrying the pace.
2. A fixed number of readers in the code.

**Reason:** The owner tunes the pace from his own test; the value sits in config with the other schedule keys.

**Status:** decided by the orchestrator

## D-250 `shut_down()` closes Jarvis once the reply is spoken

**Date:** 2026-11-14

**Decision:** How System 1 closes Jarvis.

**Chosen option:** `SelfTools` serves `shut_down` beside `reload`. On the owner's own turn it calls `ShutdownTrigger.request()`, which logs the request and sets its event; `AppLifecycle` runs `ShutdownTrigger.run(idle)`, which returns once the request is set and the controller's view is `idle`, checking every 0.1 s. The lifecycle then closes through its shutdown steps and the run exits 0. A turn from another voice returns the owner-only line.

**Alternatives considered:**
1. A shutdown that stops the app at once, cutting the reply.
2. Shutting down from a worker task.

**Reason:** The owner hears the goodbye, and the close follows the path Ctrl+D takes.

**Status:** decided by the orchestrator

## D-251 `tts.engine: qwen` speaks with Qwen3-TTS

**Date:** 2026-11-14

**Decision:** The second voice engine.

**Chosen option:** `TtsConfig.engine` is `Literal["pocket", "qwen"]`, and `tts.qwen_model`, `qwen_reference`, `qwen_reference_text` and `qwen_streaming_interval_s` carry the model folder, the reference clip, its words and the audio seconds per streamed chunk. `QwenTtsEngine.load` loads the model, prepares the reference once (mono, at the model's rate) and speaks `WARM_TEXT` once, so the reference encode and the first call's compile run at start; `synthesize` streams 24 kHz float32 chunks and ends at the next chunk once `stop` is set. `speech_output.py` maps `ENGINES` to the two constructors and `SYSTEMS` to `pocket_tts` and `qwen_tts`, and the app registers `SYSTEMS[config.tts.engine]` at startup. `BodyFacts` names `Qwen3-TTS`.

**Alternatives considered:**
1. A separate `SpeechOutput` class for the second engine.

**Reason:** The mechanical check (`research/notes/r7_n1_qwen_check.md`) loaded the 0.6B 8-bit model in 3.95 s, produced 1.20 s of audio at RMS 0.0267 with the voice `stuart_bell`, and delivered its first chunk at 0.374 s.

**Status:** decided by the orchestrator

## D-252 The heartbeat prompt reads any page or document, as far as the reading needs

**Date:** 2026-11-14

**Decision:** What `heartbeat_wiki.md` lets the reading model do.

**Chosen option:** The prompt opens on one page or document from the owner's folder — a wiki page, a note, a README or a paper — reads it with `Read`, `Glob` and `Grep`, and opens a linked page when the link is essential to judging the page. The model chooses how many calls the reading takes.

**Alternatives considered:**
1. Keeping the caps as a cost guard.

**Reason:** A model carries no count limits; the tick's dollar guard carries the cost.

**Status:** decided by the orchestrator

## D-253 Every worker open runs with persistence on

**Date:** 2026-11-14

**Decision:** How a worker session keeps its transcript across its opens.

**Chosen option:** `WorkerSession.open()` passes `{"replay": True, "persist": True}` to the gateway on every open, with `session_id` on the first open and `resume=session_id` on each reopen. `ClientFactory.options` builds a persisted session's environment from that flag (D-240): the session writes its transcript under `~/.claude/projects/`, and `resume` reads it. Every round of the session sits on disk when the next open resumes it.

**Alternatives considered:**
1. `persist` on the first open, with each reopen reading the transcript the first open wrote.
2. A fresh session on every reopen, with the earlier rounds carried in the prompt.

**Reason:** The first open and every reopen build the same options, so each round's transcript is on disk for the next open.

**Status:** decided by the orchestrator

## D-254 Document curiosity reads the owner's documents

**Date:** 2026-11-14

**Decision:** Which files a document read may choose from.

**Chosen option:** `DocumentPicker.__init__` takes keyword-only `leave_out: list[Path]` and `deny: list[str]`, and stores each leave-out folder by its real path. `_left_out()` returns those paths plus the real path of every hidden folder directly inside the root. `_list(start)` leaves out a folder whose real path lies inside one of them, skips a file a deny pattern matches by its path or its real path, and skips a text document above `DOCUMENT_GUARD` (10,000,000 bytes); a PDF reads at any size. `maintenance_builder.py` passes `paths.config_dir.parent`, `paths.data_dir` and `paths.models_dir` as `leave_out`, and `parts.policy.deny()` as `deny`.

**Alternatives considered:**
1. Skipping files by words in their names or contents.
2. Keeping the deny patterns in the picker.

**Reason:** A real path catches a hidden folder reached through a symlink with an ordinary name, and the deny patterns mark the same files the worker tools refuse.

**Status:** decided by the orchestrator

## D-255 A failing wiki refresh is logged and the next check tries again

**Date:** 2026-11-14

**Decision:** How `WikiList.run` treats a refresh that raises.

**Chosen option:** `run()` calls `refresh_if_due()` inside `try/except Exception`, logs `"Wiki refresh under {} failed"` with its traceback through `logger.exception`, sleeps `CHECK_S` (3600 s), and checks again. Cancellation propagates and ends the loop.

**Alternatives considered:**
1. A loop that ends on a failed refresh, with the lifecycle restarting it.
2. A failed refresh retried inside the same check.

**Reason:** One bad refresh, such as a kv error, a failed embedding inside `remember` or a walk error, is logged, and the next check tries again.

**Status:** decided by the orchestrator

## D-256 A curiosity steer is an idea with a strength

**Date:** 2026-11-14

**Decision:** How an open curiosity intention shapes the heartbeat's reading.

**Chosen option:** `Curiosity.next_reads` draws once per read. While steers stand, a draw below `steer_share` times their summed weight, at most 1, sends the read to one steer chosen in proportion to its weight, and `SteerPicker` picks its page; a steer that offers no page leaves the read to the undirected order. The undirected order keeps its seeded draw: below `document_share` the document picker comes first and the wiki picker second, and at or above it the other way round. `steer_share` is 0.7, `steer_half_life_days` 3.0 and `steer_dry_reads` 3 in `config/jarvis.yaml`.

**Alternatives considered:**
1. The newest open intention directs every read until `drop_intention` closes it.
2. A fixed split of the reads by count.

**Reason:** The owner's instruction of 2026-11-14 makes steering an idea whose pull follows its strength. A fresh steer at full strength takes seven reads in ten and the rest range freely; a faint steer takes less in proportion to its strength; with no steer the undirected draw runs alone, so the seeded order of every existing test holds.

**Status:** decided by the orchestrator on the owner's answer to Q1 (2026-11-14)

## D-257 Steered material comes from `FileSearch`, links and the newest pool, ranked by meaning

**Date:** 2026-11-14

**Decision:** Where the page of a topic steer comes from.

**Chosen option:** `SteerPicker.next_page` searches `FileSearch` for the subject and for the cues of every on-idea read joined with `" OR "`, adds the concept and source pages that each on-idea wiki page links to through `WikiReader`, and adds `DocumentPicker.pool`; `DocumentPicker.admitted` keeps the candidates under the listing's rules. `FileSearch.rank` scores the heads against the subject and the on-idea gists, and the highest cosine is the pick. `HEAD_CHARS` is 600 in `src/jarvis/places/file_search.py`. Step 0's measurement was stopped for machine load before it printed a line, so the plan's default holds: 600 characters, and the pool joins the candidates.

**Alternatives considered:**
1. A sqlite-vec index of the owner's documents, which needs schema version 12, a background embedding pass and a PDF text extractor.
2. The document picker's path-cosine ranking over the newest 300 files.

**Reason:** Spotlight indexes the text of the owner's files at any depth, Dropbox included, and answered a subject over the home folder in 0.30 s for 428 paths on 2026-11-14; the local embedder ranks the heads and the reading model judges the idea.

**Status:** decided by the orchestrator, in the departure from `DECISIONS_CUR` point 2 that the owner accepted (2026-11-14)

## D-258 A steer fades with time and closes when its material runs dry

**Date:** 2026-11-14

**Decision:** How long a steer stands and what closes it.

**Chosen option:** A steer's weight is one half to the power of its age over `steer_half_life_days`, at most 1. `Steers.standing()` closes a steer whose weight is below one eighth as `faded`, and one whose last `steer_dry_reads` judged reads all carry `on_subject` false as `dry`; the close stores the reason in kv under `heartbeat.steer:<id>` and then closes the intention as `done`. The reader's `on_subject` is the judgement: the second query of a steered read names the idea and asks for it. `drop_intention` closes a steer at once and `Steers.recent()` reports it as `dropped` for 14 days. Schema version stays 11.

**Alternatives considered:**
1. A cosine threshold between each read and the idea.
2. A fixed expiry date for every steer.

**Reason:** The owner's answer to Q2: a 3-day half-life closes a steer after about 9 days, the reading model's verdicts count material that runs dry, and `drop_intention` keeps its immediate close.

**Status:** decided by the orchestrator on the owner's answer to Q2 (2026-11-14)

## D-259 `curiosity_state` tells System 1 how its reading is steered

**Date:** 2026-11-14

**Decision:** How System 1 learns which ideas steer its reading.

**Chosen option:** `CuriosityTools` carries a third, read-only tool, `curiosity_state`, over `Steers`. It returns each standing steer with its id, subject, age, strength, read count, on-idea count and latest page, and each steer closed within two weeks with its age and reason (`faded`, `dry` or `dropped`); with both lists empty it says the reading ranges freely. `direct_curiosity` stores the intention and replies at once with every standing idea, and System 1 says in its own words what it will read around.

**Alternatives considered:**
1. `direct_curiosity`'s reply lists the first files found, which places a search and an embedding pass on the reply's path.
2. System 1 answers from its prompt alone.

**Reason:** The owner's answer to Q3: the state arrives on request and System 1 speaks from it in its own words.

**Status:** decided by the orchestrator on the owner's answer to Q3 (2026-11-14)

## D-260 `FileSearch` is Jarvis's one file search (owner, 2026-11-14)

**Date:** 2026-11-14

**Decision:** How Jarvis finds files by the words inside them.

**Chosen option:** One `FileSearch` in `src/jarvis/places/file_search.py` runs `mdfind -onlyin <root> <query>` under `SEARCH_S` (10 s). A hit stays inside the root's real path, outside the folders of `leave_out` (the Jarvis repository, `data/`, the model folder) and every hidden folder directly inside the root, below the root through names that start without a dot, outside every deny pattern by its path or its real path, and inside one of the folders of `inside` when given. Given a subject, the first `rank_limit` hits, `heartbeat.find_files_rank` (30) by default (D-262), come back ranked by the embedder, over each file's path and its first `HEAD_CHARS` (600) characters. `FileSearchTools` serves `find_files` read-only to System 1, System 2 and every worker; a worker's hits lie inside the folders that worker reads, its wiki folder and trusted folders. `HITS_GUARD` (5,000) bounds the paths of one search.

**Alternatives considered:**
1. A search of Jarvis's own over an index of the owner's documents.
2. Each caller's `Grep` over its folders.

**Reason:** The owner's addition of 2026-11-14: Spotlight indexes the owner's Mac already, one class gives every caller the same privacy rules, and each caller adds its own narrower folders.

**Status:** decided by the owner

## D-261 Every steered pick does bounded work

**Date:** 2026-11-14

**Decision:** What one steered pick spends on searches, admissions and embedding.

**Chosen option:** `SteerPicker.next_page` runs one `FileSearch` search for the subject and one for each of the newest `AROUND_READS` (3) on-idea reads, keeps the first `SEARCH_TAKE` (200) hits of each search, and admits each source through `DocumentPicker.admitted`, whose file checks run in one worker-thread hop and whose read times come from one `HeartbeatLog.last_reads` query. It ranks at most `heartbeat.steer_rank` (60) files, each source contributing `max(1, rank_limit // len(sources))` files. The shares are runaway guards set without a measurement, and the owner tunes them after his test.

**Alternatives considered:**
1. Ranking every hit of every search.
2. A single cap on the admitted batch serving every source.

**Reason:** Spotlight returns thousands of hits and a long-lived steer holds many on-idea reads, so the pick's embedding work follows from the caps; the per-source share keeps each search, the links and the pool in the pick.

**Status:** decided by the orchestrator after the end-of-plan verification of CUR (2026-11-14)

## D-262 The file search ranks at most `heartbeat.find_files_rank` (30) files for a subject

**Date:** 2026-11-14

**Decision:** How many hits `FileSearch.find` ranks when a subject arrives.

**Chosen option:** `FileSearch.__init__` takes `rank_limit` after `embedder`, and `find` ranks the first `rank_limit` hits and returns the ranked paths followed by `hits[rank_limit:]` in Spotlight's order, so every hit comes back and the nearest lead the list. `core_builder.py` passes `config.heartbeat.find_files_rank` (30) from `config/jarvis.yaml`. The value is a runaway guard set without a measurement, and the owner tunes it after his test.

**Alternatives considered:**
1. Ranking every hit Spotlight returns, with the hit guard as the only ceiling.
2. Returning the ranked head alone.

**Reason:** A `find_files` call rides System 1's turn, a System 2 thought or a worker step, and each ranked file costs a head read and an embedding; 30 bounds that work while the tool's reply shows the nearest paths first.

**Status:** decided by the orchestrator after the end-of-plan verification of CUR (2026-11-14)

## D-263 A steer keeps its newest 20 reads with running totals

**Date:** 2026-11-14

**Decision:** What a steer stores and what `steer_dry_reads` may ask for.

**Chosen option:** `Steers` stores the newest `KEPT_READS` (20) reads under `heartbeat.steer:<id>` as `{"reads": [...], "total": n, "on_idea": n, "closed": ...}`, where `total` and `on_idea` count every read and the reads on the idea. `standing()` and `recent()` carry the counts in `Steer.total_reads` and `Steer.on_idea_reads`, and `curiosity_state` reports them. A stored state carrying only `reads` and `closed` yields counts from its stored reads. `heartbeat.steer_dry_reads` is a `PositiveInt` of at most 20, so the dry rule reads inside the kept history. The twenty reads and the bound are runaway guards set without a measurement, and the owner tunes them after his test.

**Alternatives considered:**
1. Keeping every read, with a search and a query embedding per on-idea read on every pick.
2. Keeping 20 reads with the counts read from the kept list alone.

**Reason:** The dry rule looks at `steer_dry_reads` judged reads, and twenty covers every value its bound admits, while the running counts keep `curiosity_state` true as the list turns over.

**Status:** decided by the orchestrator after the end-of-plan verification of CUR (2026-11-14)

## D-264 The file search orders by name and by recency

**Date:** 2026-11-14

**Decision:** How `FileSearch.find` orders and sizes a search, and how a caller narrows it.

**Chosen option:** `find(words, folder=None, inside=None)` runs `mdfind -onlyin <folder or root> <words>` and returns a `FoundFiles` of the first `find_files_top` (15) entries and the total. A `folder` argument lies inside the root and becomes the `-onlyin` folder. Hits whose name holds every word of one alternative of `words`, the alternatives split at `OR`, come first, newest first by modification time; the hits matching by content alone follow, newest first. Each entry is a `FileEntry` with its path, its kind, its size and its modification time. `find_files_top` is a runaway guard on the reply size, and the total lets the model narrow its words or its folder. The search loads no model and reads no file content. The undirected document pick reads its candidates through `find` and `changed` and keeps no embedding; the embedder serves memory recall.

**Alternatives considered:**
1. Ranking the hits by embedding the subject against each file's path and head.
2. Recency alone as the order.

**Reason:** The owner's test on 2026-11-14: `mdfind -onlyin ~ <word>` gave over a thousand document and folder hits in 0.2 s; recency alone surfaced junk; names first gave the right books and wiki folders; `mdfind -onlyin ~/Programs <word>` gave 13 hits in 0.09 s.

**Status:** decided by the owner (2026-11-14); this replaces D-262's ranking.

## D-265 `list_folder` lists one folder under the file search's rules

**Date:** 2026-11-14

**Decision:** How Jarvis looks into one folder.

**Chosen option:** `FileSearch.listing(folder, inside=None)` returns a `FoundFiles` of the folder's entries under the search's root, left-out, hidden-folder and deny rules, newest first, the first `list_folder_top` (50) entries and the total. `FileSearchTools` serves it as the read-only `list_folder` tool to System 1, System 2 and every worker; a worker's entries lie inside its readable folders. A folder outside the rules answers with one line naming the folders the caller may read, and a path that opens as no folder answers with the open's error.

**Alternatives considered:**
1. The model lists a folder with `Glob`.
2. One tool that both searches and lists.

**Reason:** Decision 3 of 2026-11-14: every part of Jarvis looks into a folder the way a person would, with the search's rules and order. `list_folder_top` is a runaway guard on the reply size.

**Status:** decided by the owner (2026-11-14)

## D-266 Steering picks in the search's order

**Date:** 2026-11-14

**Decision:** How `SteerPicker` chooses the page of a topic steer.

**Chosen option:** `SteerPicker(documents, search, reader, wikis)` runs its searches in order: the subject of a topic steer, then the cues of each of the newest `AROUND_READS` (3) on-idea reads joined with `" OR "`, newest read first, then the concept and source pages that the on-idea wiki pages link to. Each search passes its files, in `FileSearch.find`'s order, to `DocumentPicker.admitted`; the first admitted file is the pick, and a search with no admitted file passes to the next. A pick stops at its first search, runs at most four searches, and `admitted` keeps round two's batched check: one worker-thread hop and one `HeartbeatLog.last_reads` query per call. A folder steer reads its folder first through `DocumentPicker.next_document`. The newest-documents pool leaves steering.

**Alternatives considered:**
1. Ranking every source's candidates by embedding against the subject.
2. The newest documents of the root as a steer's last source.

**Reason:** Decision 4 of 2026-11-14: the search's order, names first and newest first, is the ranking, and a pick loads no model. The pool existed as candidates for the meaning ranking, and unranked it offers files off the idea.

**Status:** decided by the owner (2026-11-14); the ranking parts of D-257 and D-261 give way to this order, and the caps on searches and the batched admission stay.

## D-267 The recent-document list comes from one cached Spotlight query over three document kinds

**Date:** 2026-11-14

**Decision:** How the undirected document pick finds its candidates.

**Chosen option:** `FileSearch.changed(days)` runs one Spotlight query under the root: `kMDItemContentType` equals one of `DOCUMENT_KINDS` — `com.adobe.pdf`, `net.daringfireball.markdown`, `public.plain-text` — and `kMDItemFSContentChangeDate >= $time.today(-days)`. The kept files sit in a cache, newest first, behind one `asyncio.Lock`; the cache refreshes at most once per `heartbeat.document_refresh_min` (60) minutes or when `days` changes, and `changed` returns every file it holds with its total and its status. `DocumentPicker` admits the cached list `ADMIT_BATCH` (50) at a time and takes the first unread document outside every wiki. The query holds the three kinds whose reader exists: PDF, Markdown and plain text.

**Alternatives considered:**
1. The change-date window over every content type.
2. The owner's recent talk as the undirected pick's first search.

**Reason:** The verification of 2026-11-14 measured on this Mac: `mdfind -count -onlyin ~ 'kMDItemFSContentChangeDate >= $time.today(-14)'` gave 418,571 items in 11 s; the same window over the nine document content types counted 23,870 in 0.74 s; and the owner's last 20 turns joined into one query found 0 hits. The narrow query returns inside `SEARCH_S` (10 s), one query an hour serves the pick, and the orchestrator's answer to Q1 keeps the query on the kinds a reader serves.

**Status:** decided by the orchestrator after the end-of-plan verification of round 3 (2026-11-14)

## D-268 File searches stream their output and report how they ended

**Date:** 2026-11-14

**Decision:** How a search reads `mdfind` and what every result says about its ending.

**Chosen option:** `FileSearch._search` starts `mdfind` with its output piped and reads it one line at a time inside `asyncio.timeout(SEARCH_S)` (10 s), keeping the first `HITS_GUARD` (5,000) non-empty paths. At the guard it kills the process and reports `guarded`; past `SEARCH_S` it kills the process, keeps the paths that arrived and reports `timed_out`; a search whose output ends within the time reports `complete`. `FoundFiles.status` is a required field carrying `complete`, `guarded` or `timed_out` across the boundary from `places` to the tools, the pickers and `WikiList`. `listing` reads at most `LIST_GUARD` (5,000) names of a folder before the rules and the stats run, and reports `guarded` when the folder holds more. `find_files` opens a timed-out reply with the time limit and the advice to use more precise words or a folder, says "found nothing" for an empty completed search, and opens a guarded search with "At least"; `list_folder` opens a guarded listing with the guard.

**Alternatives considered:**
1. `communicate()`, which collects the whole output before the rules run.
2. An empty result when the search runs past its time.

**Reason:** The broad change-date query returns 418,571 paths in 11 s, so a search that collects its whole output sits past `SEARCH_S` with nothing to show. The stream keeps what arrived, ends the process at the guard, and the status tells the model whether to narrow its words or name a folder.

**Status:** decided by the orchestrator after the end-of-plan verification of round 3 (2026-11-14)

## D-269 Wikis are found through Spotlight

**Date:** 2026-11-14

**Decision:** How `WikiList` finds the wiki folders.

**Chosen option:** `WikiList.find()` asks `FileSearch.folders_named(("concepts", "sources"))` for the marker folders under the root. A marker whose parent folder is named `wiki` gives a wiki at that parent's parent, mapped to the path under the root's real path in POSIX form (`""` for the root itself); each wiki is kept once and the outer-wiki rule applies, and the list sorts. `folders_named` runs `(kMDItemFSName == "concepts" || kMDItemFSName == "sources") && kMDItemContentType == "public.folder"` through the same root, hidden-folder, left-out and deny rules as a search, and carries its status. The list lives in kv under `heartbeat.wikis` with its time and refreshes once a day. `FolderWalk`, `src/jarvis/heartbeat/folder_walk.py`, its test and `heartbeat.walk_depth` leave the codebase and the configuration.

**Alternatives considered:**
1. The bounded breadth-first walk of folder names at `heartbeat.walk_depth`.

**Reason:** The verification of 2026-11-14 measured the marker query at 8 hits under a `wiki/` folder, including the Dropbox wikis under `~/Library/CloudStorage` that the walk passes over; one query a day gives the list, and the walk and its depth key leave with it.

**Status:** decided by the orchestrator after the end-of-plan verification of round 3 (2026-11-14)

## D-270 The undirected pick reads the recent-document list

**Date:** 2026-11-14

**Decision:** What the undirected document pick reads, and what the pickers and steers keep.

**Chosen option:** `DocumentPicker` takes the root, the wikis, the search, the log, `days` and the rules. The undirected pick calls `FileSearch.changed(days)` once and admits the list `ADMIT_BATCH` (50) at a time, taking the first unread document outside every wiki. `DocumentPicker` sheds `TALK_TURNS`, the `TurnLog` dependency and the unused clock; `SteerPicker` sheds its unused root; `Steer.total_reads` and `Steer.on_idea_reads` are required fields, and `Steers` reads and increments both counts in the stored state directly.

**Alternatives considered:**
1. The owner's last `TALK_TURNS` (20) turns joined into one search before the recent-document list.
2. A stored steer state with reads alone and counts derived from the kept list.

**Reason:** The verification of 2026-11-14 found 0 hits for the owner's last 20 turns joined into one query and 0 hits for one sentence, so the talk search spent a search on every undirected pick. The stored state of a steer holds `total` and `on_idea` at every write, and the reads kept for the state are the newest 20 (D-263).

**Status:** decided by the orchestrator after the end-of-plan verification of round 3 (2026-11-14)

## D-271 Undirected reading is led by the model

**Date:** 2026-11-14

**Decision:** How the heartbeat chooses the file an undirected read takes, and what stands behind that choice.

**Chosen option:** `WikiReadTick.run(start, tick_id)` runs three queries in one fresh Sonnet session at effort low over the root. The choose query carries the files and folders the owner opened within `heartbeat.recent_days` (14) days from Spotlight's `kMDItemLastUsedDate`, the root folder's listing, the pages whose gist review is due (`MemoryRepository.gists_due`, the first `heartbeat.find_files_top`), and Jarvis's concerns; a steered read adds the steer's idea and its starting page. The session browses with `list_folder` and `find_files` from `FileSearchTools` through an in-process MCP server, and with `Read`, `Glob` and `Grep` over the root, then replies with a `ReadChoice`. A path outside the root under `FileSearch.holds`, or a path that is no regular file, ends the tick as a failed read, logged with the path. The predict query gives the chosen page's title, stable topic and front matter, read by `WikiReader`, and the read query returns the gist, finding, grade and appraisal. `Curiosity.next_reads(count)` returns `ReadStart` items: `ReadStart(page, steer)` for a steered read, drawn by share and weight, and `ReadStart(None, None)` for every other read. `WikiPicker` and `wiki_picker.py` leave the codebase, with `Character.interest_page`, `character.interest.pick_share_by_lp`, `heartbeat.reread_after_h`, `heartbeat.document_days`, `heartbeat.document_share` and `heartbeat.document_refresh_min`.

**Alternatives considered:**
1. The code pick over unread, changed and due wiki pages with a document share (`WikiPicker`).
2. The owner's recent talk as the first list.

**Reason:** The owner's decision of 2026-11-14: the model chooses better when it can look around the way a person opens recent files and browses a folder, and the starting lists give it the same ground. The due gist pages keep the review schedule a reader.

**Status:** decided by the owner (2026-11-14)

## D-272 `find_files` with no words shows what the owner opened lately

**Date:** 2026-11-14

**Decision:** What `find_files` returns for a call with no words, and where a file search gets the recently opened files.

**Chosen option:** `FileSearch.recent(folder=None, inside=None)` runs `mdfind -onlyin <folder or root> -attr kMDItemLastUsedDate` with the query `kMDItemLastUsedDate >= $time.today(-recent_days)`, reads its output under `SEARCH_S`, and parses each line's `   kMDItemLastUsedDate = <date>` value with the format `%Y-%m-%d %H:%M:%S %z`. A path stays when it passes the root, left-out, hidden-folder and deny rules; the result holds the first `heartbeat.find_files_top` entries, newest opened first, with the total and the status, and an entry Spotlight records no date for sorts last. `find_files` with empty or blank words calls `recent`; with words it keeps D-264's order, name matches newest first, then content matches newest first. `changed`, `DOCUMENT_KINDS`, `document_refresh_min`, `refresh_s` and its clock leave `FileSearch`: every recent call runs one query bounded by `SEARCH_S`.

**Alternatives considered:**
1. A cache of changed documents refreshed once an hour.
2. The owner's recent talk as the recent list.

**Reason:** The owner's decision of 2026-11-14: `find_files` with no words starts where he works today, from Spotlight's own record of what he opened. One call limited to the repository on 2026-11-14 printed `<path>   kMDItemLastUsedDate = 2026-11-13 13:55:57 +0000` per hit.

**Status:** decided by the owner (2026-11-14)

## D-273 A read session's turn cap

**Date:** 2026-11-14

**Decision:** The one session in Jarvis with a cap on the turns of one query.

**Chosen option:** `heartbeat.max_turns` (12) caps the turns of each query of the heartbeat's read session, beside `heartbeat.max_budget_usd`. `ClientFactory.options` takes `max_turns: int | None = None` and passes it to `ClaudeAgentOptions.max_turns`; the SDK counts the turns of one query, and the tick runs three queries. Every other session passes no value and keeps the CLI default. The owner set the cap as a runaway guard on a model that browses without end.

**Alternatives considered:**
1. The USD cap alone.

**Reason:** The owner's decision of 2026-11-14: a read session that browses costs a bounded number of turns and a bounded dollar amount, and the cap sits far above a normal read; a model that stops at it leaves a tick with no parsable reply, logged as a failed read with its cost.

**Status:** decided by the owner (2026-11-14)

## D-274 Any file type

**Date:** 2026-11-14

**Decision:** What limits the files a read takes, and how a large file stays within memory.

**Chosen option:** `DocumentPicker` keeps the folder pick of a folder steer and `admitted` for a steer's search hits, under the left-out and deny rules; `DOCUMENT_SUFFIXES`, `DOCUMENT_GUARD` and `ADMIT_BATCH` leave, with the document-kind and size filters. `WikiReader.read` gives the first `READ_GUARD` (10,000,000) characters of a text file, and the first `READ_GUARD` bytes of a PDF for its digest, so any file type reaches the reader within that bound. The model judges a file by reading it, and a file that reads as noise or binary data is a reason to choose another. The file search and the reading path use no embedding; memory recall, places and `WikiTopics` keep the embedder, which files a prediction's topic and leaves reading to the read session.

**Alternatives considered:**
1. A reader for each file kind.

**Reason:** The owner's decision of 2026-11-14: the model judges a file by reading it, and a text reader with a character guard takes a video, a book or a note within the same memory bound.

**Status:** decided by the owner (2026-11-14)

## D-275 One access rule

**Date:** 2026-11-14

**Decision:** Which folders and files every session may read, and what the file search leaves out.

**Chosen option:** `paths.data_dir`, by its path and its real path, is closed to every session through `WorkerPolicy.deny`, which appends both spellings to `access.deny_read`; a worker whose task writes inside a folder `jarvis_roots` names gets `access.deny_read` alone. `access.deny_read` is the per-Mac list of folders and files kept closed on this Mac, held in the `access` section of `config/jarvis.yaml` and applied to every session through `FolderPolicyHook` and the settings file `WorkerPolicy.write` produces. The Jarvis repository, `models/` and `config/local.yaml` are readable. `FileSearch` leaves out the data folder, every hidden folder directly inside the root and every pattern of `access.deny_read`, by its path or its real path; `DocumentPicker` carries the same deny list for steer picks.

**Alternatives considered:**
1. A separate list of Jarvis's own data patterns beside the credential list.

**Reason:** The owner's decision of 2026-11-14: one rule covers Jarvis's data folder and one list covers the folders this Mac keeps private, so every session and every search reads the same closed set. The repository, the model folder and `local.yaml` open to reading for workers that maintain Jarvis.

**Status:** decided by the owner (2026-11-14)

## D-276 A volume for each speech engine

**Date:** 2026-11-14

**Decision:** Which volume each speech engine plays at, where the gain is applied, and what it does to barge-in.

**Chosen option:** `tts.pocket_volume_db` and `tts.qwen_volume_db` set each engine's gain in signed decibels, Pocket TTS `+12` and Qwen3-TTS `0`. The owner measured his clips: Pocket at -35 dBFS RMS with peaks at -17 dBFS, Qwen at -22 dBFS RMS with peaks at -5 dBFS. `+12` dB is an amplitude factor of 3.98, which moves Pocket's RMS to -23 dBFS and its peaks to -5 dBFS, level with Qwen and 5 dB under clipping. `SpeechOutput._synthesize` multiplies every chunk an engine yields by `10 ** (volume_db / 20)` of the active engine and clips it to [-1, 1] on the tts thread before the chunk enters its lane; one multiply and one clip per chunk, outside the player's lock and the device callback. At `0` dB the factor is 1.0 and the samples play as synthesised. The clip bank holds no code; a clip bank built later shares the volume when its samples pass `_synthesize`. With `audio.voice_barge_in: true`, the echo of Pocket reaches the microphone 12 dB louder, which raises the VAD probability on Jarvis's own voice toward `vad_barge_in` (0.85); `BargeInDetector` fires on `barge_in_min_words` words absent from the clause in play, and a louder echo raises the odds of a mis-transcribed novel word, while the muted-name search hears the louder echo too. The tuning levers are `vad_barge_in`, `barge_in_min_words` and `pocket_volume_db`; Qwen at `0` dB plays unchanged.

**Alternatives considered:**
1. One volume shared by both engines.

**Reason:** The owner's decision of 2026-11-14: each engine's measured level sets its gain, so the two engines sound equally loud and the measured clips stay 5 dB under clipping. `_synthesize` is the one place every engine chunk passes through, on the tts thread, so every engine carries the gain outside the device callback.

**Status:** decided by the owner (2026-11-14)

## D-277 One worker, chosen by model and effort

**Date:** 2026-11-14

**Decision:** What a background task carries, and how System 1 chooses its worker.

**Chosen option:** A task is a question, a model and an effort. `start_task` takes `model` (required: `haiku`, `sonnet` or `opus`) and `effort`, with the guide "haiku for quick and simple work, sonnet for moderate work, opus for hard work where speed matters less"; `relaunch_task` carries the same guide. `TaskKind` leaves `contracts/literals.py`, `contracts/__init__.py`, `TaskRequest`, `WorkerEvent`, `START_TASK_SCHEMA`, `ContextAssembler` and every branch on it; the reflection task lines carry `effort <effort>, model <model>` in its place. Every worker carries the same tools: `Read`, `Glob`, `Grep`, `WebSearch` and `WebFetch` when `workers.allow_web` holds, `think`, `recall_deep`, `find_files`, `list_folder`, and the write tools for the folders the owner names. The escalation record, the folder survey and the night questions start their tasks with their model and effort.

**Alternatives considered:**
1. Four task kinds, each with its own prompt sheet.
2. A `kind` that selects the worker's tool set.

**Reason:** The owner's decision of 2026-11-14: one worker answers, researches, changes code and writes a document, and the model and the effort set how deep it goes and how fast it returns. The write folders keep the owner's rule that tasks change only the folders he names.

**Status:** decided by the owner (2026-11-14)

## D-278 One worker prompt of mechanics

**Date:** 2026-11-14

**Decision:** What the worker's system prompt states, and where the kind sheets' taste lines go.

**Chosen option:** `config/prompts/worker.md` states what a worker is, its folders, its tools, read scope, write folders, asking through `think`, evidence, places, when it is done, its spoken answer, messages and output. The four `worker_<kind>.md` sheets leave `config/prompts/`. Their taste lines — how to check an answer, how to check research, how to change code, how to write a document — stay word for word in `research/notes/r7_worker_kind_sheets.md`, named by `docs/BACKLOG.md` item 29 as the seed text of the learned worker types. The sheets' lines on folders, reporting and being done join `worker.md`. Taste reaches workers through the enclave, the learned principles and the facts they carry.

**Alternatives considered:**
1. The four sheets, chosen by kind.
2. The taste lines inside `worker.md`.

**Reason:** The owner's decision of 2026-11-14: a prompt states how a worker works, and taste comes from the owner's corrections, later kept as learned worker types.

**Status:** decided by the owner (2026-11-14)

## D-279 The task store writes one kind and the schema stays at version 11

**Date:** 2026-11-14

**Decision:** What the `worker_tasks.kind` column stores in round 7.

**Chosen option:** The database stays at schema version 11. `worker_tasks.kind` is a required column whose CHECK admits `answer`, `research`, `code` and `write`. `TaskStore` writes the module constant `TASK_KIND = "answer"` for every new task, the value the table's CHECK admits, and reads a stored row with its kind ignored. An upsert runs `INSERT ... ON CONFLICT(task_id) DO UPDATE` over every column except `kind`, so a rewritten task keeps its stored kind and its rowid. Stored rows keep their kinds.

**Alternatives considered:**
1. Schema version 12 with a nullable `kind`.
2. `INSERT OR REPLACE`, which writes every column.

**Reason:** The owner's amendment of 2026-11-14: the database stays at schema 11, and the fixed `answer` satisfies the constraint on every database.

**Status:** decided by the owner (2026-11-14)

## D-280 Voices are named files in `config/voices/`

**Date:** 2026-11-14

**Decision:** How a speech voice is stored, named and checked.

**Chosen option:** `config/voices/` holds one voice per name: `<name>.wav` (the reference clip), `<name>.txt` (its exact words) and `<name>.md` (the description that made it). `tts.voices_dir: config/voices` and `tts.qwen_voice: jarvis` replace `qwen_reference` and `qwen_reference_text`; `tts.voice` is a name from Pocket TTS's own voice set. `QwenTtsEngine` reads the clip and the words of `qwen_voice` from `voices_dir`. The voice `jarvis` ships as `config/voices/jarvis.wav`, `jarvis.txt` and `jarvis.md`, copied from `research/voice_samples/r7_jarvis_voice/` with description A of `research/voice_samples/r7_qwen_butler/README.md`. In voice mode, `Preflight.check_voice` stops the start with one sentence that names the voice, the place Jarvis looked in and the names available: a Qwen clip or words missing from `voices_dir`, or a Pocket name outside Pocket TTS's own voice set.

**Alternatives considered:**
1. The clip path and its words as two config keys.
2. A WAV path in `tts.voice` for cloning, through Pocket.

**Reason:** The owner's decision of 2026-11-14: a voice is three files with one name, and a missing voice stops the start with one line that names it. Cloning belongs to Qwen, through `config/voices/`.

**Status:** decided by the owner (2026-11-14)

## D-281 `paths.folder_description` leaves

**Date:** 2026-11-14

**Decision:** What `PathsConfig` holds for the root folder.

**Chosen option:** `PathsConfig` holds `data_dir`, `models_dir`, `config_dir` and `wiki_dir`. `BodyFacts.home()` states the folder in its one line. The config key, its tests, its ARCHITECTURE rows and its README row leave with it. `config/local.yaml` may keep its own line; the config model ignores that key.

**Alternatives considered:**
1. The key with an empty default.
2. The folder's description inside `config/personality/`.

**Reason:** The owner's decision of 2026-11-14: config holds what the code uses, and the home folder states itself.

**Status:** decided by the owner (2026-11-14)

## D-282 System 1's and System 2's tool results reach the debug log

**Date:** 2026-11-14

**Decision:** Where the tool results of the two selves are logged, and the size of one log line.

**Chosen option:** `logging.tool_result_chars: 2000` is a runaway guard on one log line. With `log_chars` set, `SdkSession` writes each tool result to the debug log with its tool's name, its first `log_chars` characters and its error mark; the `ToolOutcome` carries the whole text. `ClaudeGateway` takes `tool_log_chars` and passes it to the `responder` and `reflect` sessions through `LOGGED_ROLES`; every other role runs with `log_chars` unset. `CoreBuilder` passes `config.logging.tool_result_chars`.

**Alternatives considered:**
1. Every tool result in full.
2. Every role logged.

**Reason:** The owner's decision of 2026-11-14, after the live check: the log traces an answer to the tool that returned it, and the count keeps the log file bounded.

**Status:** decided by the owner (2026-11-14)

## D-283 `jarvis fetch-models` fetches the Qwen3-TTS model

**Date:** 2026-11-14

**Decision:** How the Qwen3-TTS weights reach `models_dir`.

**Chosen option:** `MODEL_NAMES` gains `qwen`. `ModelFetcher` downloads `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit` at revision `50f45ef0047cde7e84c2ef04326acb8ada2436a7` with `snapshot_download(cache_dir=models_dir)`, landing at `models/models--mlx-community--Qwen3-TTS-12Hz-0.6B-Base-8bit/snapshots/50f45ef0047cde7e84c2ef04326acb8ada2436a7`, the path `tts.qwen_model` names. A bare `jarvis fetch-models` downloads every model, Pocket and Qwen both, so the owner switches engines after one fetch; `jarvis fetch-models qwen` downloads Qwen alone. `Preflight`'s missing-Qwen-model line names `jarvis fetch-models qwen`.

**Alternatives considered:**
1. The Qwen download when `tts.engine` is `qwen`.
2. A subcommand of its own.

**Reason:** The owner's amendment 2 of 2026-11-14: the engine setting governs RAM, and the disk holds both models.

**Status:** decided by the owner (2026-11-14)

## D-284 The prompt vocabulary admits the three model names

**Date:** 2026-11-14

**Decision:** Which words the prompt vocabulary test allows.

**Chosen option:** `tests/config/test_prompts.py` drops `haiku`, `sonnet` and `opus` from `BANNED`, since `responder.md`'s routing guide names the three worker models as Jarvis's own words. Every other banned term stays.

**Alternatives considered:**
1. A routing paragraph that names the models through other words.
2. A reviewed exception in `tests/personality/test_prompt_phrasing.py`.

**Reason:** The owner's routing guide names the models, so they are Jarvis's vocabulary.

**Status:** decided by the orchestrator (2026-11-14), from the owner's guide

## D-285 The branch lands as a file port

**Date:** 2026-11-14

**Decision:** How the tested automation of `exp/automation` reaches main.

**Chosen option:** The branch's new files are copied whole with `git restore --source=exp/automation --worktree` (`src/jarvis/mac/`, `tests/mac/`, `src/jarvis/config/automation_config.py`, `tests/config/test_automation_config.py` and `research/notes/r7_automation.md`), and the ten shared files are edited by hand to hold the branch's hunks and drop the `browse` kind. `pyobjc-framework-eventkit==13.0` is the one package added.

**Alternatives considered:**
1. A cherry-pick of 56cabff and dd8258c.
2. A rewrite of the branch's classes on main.

**Reason:** The branch's code is the code the owner tested, and main's later work conflicts in the task kinds, the schema migration, the board files and the prompts; the file port keeps the tested bodies whole.

**Status:** decided by the orchestrator

## D-286 The `mac` component on main

**Date:** 2026-11-14

**Decision:** Where Jarvis's acts on the Mac live, and how their results reach System 1 and the workers.

**Chosen option:** A package `src/jarvis/mac/`, one class per file, exported through `Mac` and `MacTools`. `Mac(config, owner_label, parse, local, stage)` builds `OsaRunner`, `AppLauncher` and `FocusKeeper`, then each app behind its switch with lazy imports: calendar (`EventStore`, `ReminderBook`, `ReminderFlags`, `CalendarBook`, `RemindersTools`, `CalendarTools`), mail (`MailApp`, `MailReader`, `MailEditor`, `MailSender`, `MailTools`), the players (`PlayerRemote`, `MusicLibrary`, `MusicTools`, `SpotifyRemote`, `SpotifyTools`) and Chrome (`ChromeOpener`). `MacTools.worker_tools()` returns every tool of every set, fresh on each call; `MacTools.mind_tools(owner, submit, origin)` returns System 1's quick set and the mail trio. Every script is a module constant run through `OsaRunner` in Jarvis's own process, and text from the model or the owner reaches a script through argv. Records cross the boundary as pydantic models: `CalendarEvent`, `ReminderItem`, `MailHeader`, `NowPlaying` and `Recurrence`.

**Alternatives considered:**
1. One MCP server per app.
2. A subprocess per script, spawned by the worker.

**Reason:** One component holds the app adapters, and the scripts run where the terminal app holds the TCC grant.

**Status:** decided by the orchestrator

## D-287 Calendar and Reminders through EventKit, `flagged` through scripting

**Date:** 2026-11-14

**Decision:** How Jarvis reads and writes calendars and reminders, and which parts of the two scripting dictionaries become tools.

**Chosen option:** Reminders go through EventKit in Jarvis's process (`pyobjc-framework-eventkit==13.0`) for create, edit, complete, delete, a due date-time, a due date alone, an undated reminder, priority, notes, URL, recurrence, move between lists, and list create, rename and delete. Calendar goes through EventKit for calendars with their account (the EventKit source), events create, edit and delete, all-day events, recurrence rules, alarms, availability, URL and attendees read. Every call runs on a thread with a deadline of `automation.eventkit_timeout_s`, and a save that returns an error raises `RuntimeError`. `flagged` goes through the Reminders scripting dictionary in `ReminderFlags`, with a hidden start and the front restored. The dictionary parts left out, each with its reason: Calendar.app's view commands (`switch view`, `view calendar`, `reload calendars`, `GetURL`, `show`) are display actions a spoken request reaches through the calendar itself; the Reminders scripting repeats every property EventKit serves, and `flagged` joins it.

**Alternatives considered:**
1. JXA through Calendar.app and the Reminders app for every operation.
2. A dedicated EventKit helper process.

**Reason:** EventKit answers in milliseconds (0.009 s for 44 reminders) and returns typed objects for every calendar, and the scripting dictionary carries `flagged`, the one property beyond EventKit's own set.

**Status:** decided by the orchestrator

## D-288 Mail through JXA with existence markers

**Date:** 2026-11-14

**Decision:** How Jarvis reads and acts on Mail, and which parts of Mail's dictionary become tools.

**Chosen option:** `MailApp` runs fixed JXA scripts through `OsaRunner`, Mail's scripting interface. `MailReader` reads the unified inbox and any account or mailbox, `MailEditor` marks, flags, junks, moves and adds mailboxes, and `MailSender` sends, replies, forwards and trashes. Every text value reaches a script through argv, and lists pass as JSON. `LOCATE` resolves a mailbox and a message and throws `NO_MAILBOX`, `NO_ACCOUNT` or `NO_MESSAGE`; `ask` maps those markers to a `ValueError` naming what exists, and `ask_loaded` repeats a read while Mail loads its inbox (`-1719`, `-1728`). `automation.mail_guard` (40,000) bounds one message body, and `automation.mail_timeout_s` (480) bounds one call. The dictionary parts left out, each with its reason: Mail's configuration classes (rules, LDAP servers, SMTP servers, account settings and preferences) are the owner's Mail setup; saving attachments to disk writes files outside the worker's write roots; `redirect` and `bounce` pass a message on, which `forward` covers.

**Alternatives considered:**
1. The SCAN script over the newest messages.
2. The Envelope Index under `~/Library/Mail`, which needs Full Disk Access.

**Reason:** JXA is Mail's scripting interface, and the existence markers answer an unknown mailbox at once where Mail's loading codes would repeat the read for minutes.

**Status:** decided by the orchestrator

## D-289 Apple Music and Spotify as two tool sets

**Date:** 2026-11-14

**Decision:** How the two players split into tools, and which parts of their dictionaries become tools.

**Chosen option:** `MusicTools` serves Apple Music: the library through `MusicLibrary` (search, playlists, ratings, AirPlay, EQ) and the settings through `PlayerRemote` (volume, shuffle, repeat, position), with the AppleScript templates for play, pause, next, previous and the state read. `SpotifyTools` serves Spotify's play, pause, next, previous, URI play, sound volume, position, shuffle and repeat, with `spotify url` in the state record. Each app has its own tool set, and `automation.music` and `automation.spotify` switch them independently. Music queues through a playlist: `music_playlist_add` puts songs in one and `music_play` plays it, which the tool descriptions state. The dictionary parts left out, each with its reason: Music's windows, printing, visuals, encoders, convert, export, download, refresh, reveal, select, audio CDs and radio tuners are display and file actions outside a spoken request; Spotify's dictionary serves playback alone, so a worker finds a track's link with web search and plays its URI.

**Alternatives considered:**
1. One player tool set selected by config.
2. The Spotify Web API for playback.

**Reason:** The two dictionaries differ, and a set per app lets the owner switch both on and the model choose the app.

**Status:** decided by the orchestrator

## D-290 Who holds which tools

**Date:** 2026-11-14

**Decision:** Which tasks and selves carry the Mac tools.

**Chosen option:** A task the owner starts (`started_by` `quick` whose `origin_turn_id` `OwnerTurn.holds` counts as the owner's) carries every tool of every app switched on, and the Chrome tools when `automation.chrome` is on. Every other task carries `think` and its recall tools alone. System 1 carries the quick set: `calendar_events`, `calendar_add`, `reminders_open`, `reminder_add`, `reminder_done`, `mail_unread` and `mail_read` (each starts a background task), `mail_reply` (opens Mail's reply window), `music_control`, `music_now_playing`, `spotify_control` and `spotify_now_playing`, plus `confirm_action` and `drop_action` from the gate. Each acting or private quick tool runs on the owner's own turn; the two `*_now_playing` tools serve every voice. System 2 carries its reflection tools alone.

**Alternatives considered:**
1. Every task carries the Mac tools.
2. Owner gating on every Mac tool.

**Reason:** The owner's private life opens on his own words, and the turn he spoke on is the proof that the request is his.

**Status:** decided by the orchestrator

## D-291 System 1's mail reads run as background tasks

**Date:** 2026-11-14

**Decision:** How System 1 asks for the owner's mail, and which model carries the read.

**Chosen option:** `mail_unread` and `mail_read` submit a task through the worker pool with effort `low`, `started_by="quick"`, the turn's conversation and turn ids, and `automation.mail_model` (haiku in the shipped file). The `deliver` argument tells the pool when the result comes back to System 1. The tool returns as the pool accepts the task and names its id. The worker reads through `MailReader`, and each read ends within `automation.mail_timeout_s` (480 s).

**Alternatives considered:**
1. The mail read on System 1's turn.
2. A dedicated mail process outside the worker pool.

**Reason:** The WHOSE query answers in 43 to 48 s on a large inbox, so the read runs in the background while the conversation continues, and the worker's own limit covers it.

**Status:** decided by the orchestrator

## D-292 The focus keeper gives the front back

**Date:** 2026-11-14

**Decision:** How an act on an app leaves the app the owner works in.

**Chosen option:** `FocusKeeper` holds two fixed System Events scripts. `front()` returns the frontmost process as `(pid, bundle_id)`; `restore(before, app_bundle)` gives the front back to `before` through `processes.whose({unixId})[0].frontmost = true` when the app holds it, and returns whether it did. `front()` answers a System Events error, a timeout or a malformed line with a logged `None`; `restore` answers the same errors with a logged `False`. `PlayerRemote.act`, `MailReader.unread` and `MailReader.read` read the front before their first script and call `restore` on every path, an `AccessError` included. `MailReader.reply` leaves Mail in front, where the owner reads the draft. `ChromeOpener.ready` reads the front before a launch and restores it after the wait.

**Alternatives considered:**
1. Bringing the earlier app forward with `tell application ... to activate`.
2. The keeper around every app act, Chrome included.

**Reason:** System Events raises a process by pid, the identity the keeper read before the act, and every act that can take the front puts it back.

**Status:** decided by the orchestrator

## D-293 The approval gate

**Date:** 2026-11-14

**Decision:** How a send or a delete waits for the owner's yes.

**Chosen option:** `StagedAction` (pydantic, with `arbitrary_types_allowed`) holds `action_id` (`new_id("A")`), `readback`, `staged_ts` and `run`. `ApprovalGate(turns, owner, owner_label, expiry_s, clock)` stages an action with its read-back and returns the id; `confirm_action` reads the latest user turn and runs the action when that turn's `t_start` is later than `staged_ts` and `OwnerTurn.holds` counts it as the owner's. The answers come in this order: unknown id; expiry after `automation.approval_s` (600 s), which drops the action; a latest turn at or before the staging; a latest turn from another voice. A confirmed action leaves the staged set before it runs, so it runs once; success answers `Done: {result}` and logs at INFO, and a raising action answers `{id} failed: {error}` and logs at WARNING. `drop_action` ends a staged action. Both tools belong to System 1.

**Alternatives considered:**
1. A comparison of the turn's `created_ts` with `staged_ts`.
2. A prompt rule that asks the model for the owner's yes.

**Reason:** The owner's instruction began before the worker staged the action, so its `t_start` is earlier than `staged_ts`; a stale yes fails the same check; a newer other voice fails the owner test; a withdrawn early reply ends before its tools run.

**Status:** decided by the orchestrator

## D-294 The principle in the enclave

**Date:** 2026-11-14

**Decision:** Where the owner's rule for sends and deletes lives in the constitution.

**Chosen option:** `config/personality/core.md`, section `## Boundaries` (an enclave section, `character.constitution_sections`), ends with this paragraph: "Sending anything in your name and deleting anything happen after I read the exact action back to you and you answer with a clear yes, typed or in your own recognised voice. Only you approve: a yes from anyone else leaves the action waiting for yours. I learn how you say yes. This holds for every way I act, the shell included."

**Alternatives considered:**
1. The rule in a prompt of its own.
2. The rule in code alone.

**Reason:** Every session reads the enclave, the principle states the rule the gate enforces for typed tools, and shell deletes rest on the principle.

**Status:** decided by the orchestrator

## D-295 Chrome for every owner-started worker, opened lazily by a hook in the background

**Date:** 2026-11-14

**Decision:** How a worker's browser tools reach the owner's Chrome.

**Chosen option:** `ClientFactory.options(..., chrome=...)` adds `extra_args["chrome"]`, appends `mcp__claude-in-chrome` to `allowed_tools` in safe mode, and adds a `PreToolUse` `HookMatcher` on `mcp__claude-in-chrome__.*` carrying `ChromeHook`. The hook awaits `ChromeOpener.ready()`: True passes the call, and False denies it with the reason "Chrome is still opening; try the browser again in a moment." and logs at WARNING. `ready()` runs once under an `asyncio.Lock`, returns at once when connected, else reads the front, launches with the JXA `LAUNCH` constant and the bundle (AppleScript `launch` opens the app in the background), polls `_connected` every `poll_s` to `deadline_s`, and restores the front on both outcomes. `WorkerOptions.chrome` carries the readiness callable, and `TaskWorker` passes it for an owner-started task when `automation.chrome` is on. `automation.chrome_bundle` names the browser.

**Alternatives considered:**
1. Chrome opened before the session opens (the branch's route).
2. A browser tool set of our own.

**Reason:** A worker holds the Claude in Chrome tools from its first call, and a closed Chrome opens in the background on that call with the front given back.

**Status:** decided by the orchestrator

## D-296 One assistant name through `listen.name` and `{name}`

**Date:** 2026-11-14

**Decision:** Where the assistant's name comes from.

**Chosen option:** `listen.name` (already read by the wake word) is the one source. `PromptLibrary(prompts_dir, run_dir, owner, name)` replaces `{owner}` and then `{name}` by plain string replacement; every construction in src passes `config.listen.name`, and the tests pass `"Jarvis"`. Every literal `Jarvis` in `config/prompts/*.md` becomes `{name}`. Code identifiers, the package name, log lines, UI display strings, `config/voices/jarvis.*` and the lexicon term keep their names; the lexicon's header comment records that its first term is the assistant's name and matches `listen.name`. The UI work for the configured name is backlog A8.

**Alternatives considered:**
1. A second `identity.name` key.
2. A name per prompt.

**Reason:** The wake word already reads `listen.name`, and one key keeps one fact.

**Status:** decided by the orchestrator

## D-297 The `[Lead]` tag and neutral words in code strings

**Date:** 2026-11-14

**Decision:** How code-built prompt strings name System 1 and the assistant.

**Chosen option:** The worker message tag `[Jarvis]` becomes `[Lead]`, which `worker.md` explains as the quick self who set the task. `RESTART_PROMPT`, `FRESH_PROMPT`, `THINK_DESCRIPTION`, `RELAUNCH_PROMPT`, `THINK_RESULT`, the history line, and the strings of `SelfTools`, `CuriosityTools`, `PlaceBook`, `Calibration`, `CandidateDecider`, `TranscriptRenderer`, `TraitExport` and `Preflight` take neutral role words ("the lead", "the quick self", "the check"). Log lines and code identifiers keep their wording.

**Alternatives considered:**
1. `{name}` in the code strings.
2. The literal assistant name throughout.

**Reason:** `{name}` renders from the prompt library, and a code string that reaches a model states the role the model plays.

**Status:** decided by the orchestrator

## D-298 `config/local.yaml` loads by itself

**Date:** 2026-11-14

**Decision:** Which override file the CLI loads.

**Chosen option:** `cli.LOCAL = Path("config/local.yaml")`. The override is `args.config` when given, else `LOCAL` when it exists, else None. `--config` names another file in place of `config/local.yaml`; the help text is "YAML file overriding config/jarvis.yaml; config/local.yaml when left out". `JarvisConfig.load` merges the override key by key. Pydantic ignores unknown keys, so an owner's file with earlier keys loads.

**Alternatives considered:**
1. An explicit `--config config/local.yaml` on every run.
2. A second defaults layer beside `config/jarvis.yaml`.

**Reason:** The owner's settings apply on every run, and the command line names another file when needed.

**Status:** decided by the orchestrator

## D-299 The `automation` section

**Date:** 2026-11-14

**Decision:** What `AutomationConfig` holds, and how the switches treat it.

**Chosen option:** `AutomationConfig` on `JarvisConfig` after `workers` holds `chrome`, `chrome_bundle`, `chrome_ready_s`, `calendar`, `eventkit_timeout_s`, `mail`, `mail_model`, `mail_timeout_s`, `mail_guard`, `music`, `spotify`, `osa_timeout_s`, `library_timeout_s`, `poll_s` and `approval_s`, every switch off in the shipped file. `Mac` builds each area behind its switch with a lazy import, so EventKit loads with `calendar` and the area's classes build on its first use. The branch keys `chrome_app`, `browse_model`, `player` and `player_app` leave; the owner's `local.yaml` turns `music` and `spotify` on in their place and names `chrome_bundle` in place of `chrome_app`, and his file with the earlier keys still loads (A7). The stale-key sweep of D-300 keeps the fields the code reads.

**Alternatives considered:**
1. One switch for every app.
2. A package per app.

**Reason:** Each Mac area has its own permissions and its own cost, and a switch per area lets the owner open the ones he uses.

**Status:** decided by the orchestrator

## D-300 The stale-key sweep

**Date:** 2026-11-14

**Decision:** How a config field with no reader leaves the models.

**Chosen option:** A sweep lists every field of every config model beside the source lines that read it. A field that the source reads in no access form (`.name`, `getattr`, `model_dump`, `["name"]`, a nested model) leaves its model, `config/jarvis.yaml` and the `EXPECTED` table of `tests/config/test_jarvis_config.py`; each removal goes to the board with its grep evidence. Fields of `vision` stay, since the camera code stays in the repository. The stage R8A sweep printed `responder context_window` and `reflection context_window`; each reads through its model's `_ordered` validator, which enforces `carry_verbatim < handover_at < force_at < context_window`, and the config tests assert that bound, so both stay in their models, `config/jarvis.yaml` and `EXPECTED`.

**Alternatives considered:**
1. Every field stays until a plan removes it by name.
2. A test that fails on an unread field.

**Reason:** Config holds what the code uses; a model validator is a reader, and the board line carries its evidence. The stage R8A sweep leaves every field in place.

**Status:** decided by the orchestrator

## D-301 `--` follows every osascript script

**Date:** 2026-11-14

**Decision:** How model text reaches an osascript script.

**Chosen option:** Every osascript call writes `--` after its last script line, so argv reaches the script whole. Model text such as an account named `-e…` arrives as one argument: `osascript -e 'on run argv' -e 'return item 1 of argv' -e 'end run' -- "-e"` prints `-e`.

**Alternatives considered:**
1. One script string that parses its own arguments.
2. Model text escaped before it reaches the command line.

**Reason:** `--` closes osascript's options, and every argument after it reaches the script through argv.

**Status:** decided by the orchestrator

## D-302 The gate approves after the read-back

**Date:** 2026-11-14

**Decision:** When the gate approves a staged send or delete.

**Chosen option:** `confirm_action` checks the id and the expiry (`automation.approval_s`, 600 s), then approves when three conditions hold: the worker question that carries the action's id reached System 1 at `presented_ts` through `present`; an assistant turn starts at or after `presented_ts`; the latest user turn is the owner's own and starts after that assistant turn's `t_end`. An owner turn about something else between the staging and the read-back approves nothing.

**Alternatives considered:**
1. A latest user turn that starts after `staged_ts` approves the action.
2. The model's reading of the owner's answer approves the action.

**Reason:** The owner says yes to the read-back he heard, and the three conditions state that exchange: the question reaches System 1, System 1 speaks, the owner answers.

**Status:** decided by the orchestrator

## D-303 An approved action runs as a background task

**Date:** 2026-11-14

**Decision:** How an approved action runs.

**Chosen option:** `confirm_action` starts the action as a background task and answers at once; the outcome reaches the task through `WorkerPool.message` (the gate's `report` callable) as a `done`, `failed` or timed-out line. A timed-out line says the action may have run and names the Sent mailbox check before the task stages the action again. Approval removes the action, so a second call meets the unknown id.

**Alternatives considered:**
1. The action awaits inside System 1's tool call.
2. A timed-out action reports the timeout alone.

**Reason:** The gate leaves the conversation's critical path, and the task that asked receives the outcome and decides the next step.

**Status:** decided by the orchestrator

## D-304 A move to a trash mailbox stages as a delete

**Date:** 2026-11-14

**Decision:** How `mail_move` treats a move to a trash mailbox.

**Chosen option:** A move whose `to_mailbox` names a trash mailbox (`TRASH_NAMES`: trash, deleted messages, deleted items, bin) stages as a delete; the read-back names the message and its mailbox, and the sender's `trash` runs on the owner's yes. Every other move runs through the Mail editor.

**Alternatives considered:**
1. Every move stages.
2. A trash move runs at once and reports its result.

**Reason:** A trash move loses the message the way a delete does, and one read-back covers both.

**Status:** decided by the orchestrator

## D-305 An empty override file overrides nothing

**Date:** 2026-11-14

**Decision:** How an override file holding no keys loads.

**Chosen option:** An empty override file loads as an empty mapping, so the shipped defaults and the loaded values stand. A file holding only comments loads the same way.

**Alternatives considered:**
1. An empty file raises at load.

**Reason:** The merge applies the keys a file holds; a file that holds none leaves every value in place.

**Status:** decided by the orchestrator

## D-306 The reminder flag finds the reminder by list and name

**Date:** 2026-11-14

**Decision:** How the Reminders flag finds its reminder.

**Chosen option:** `ReminderFlags.set` finds the reminder in the named list by its name, reads its scripting id, and matches that id to the reminder before it sets the flag. One lookup takes 0.4 s; a search across every list takes 8 s (`research/notes/r8_live_A.md`).

**Alternatives considered:**
1. The flag searches every list of every account by name.
2. The flag reads the reminder through EventKit.

**Reason:** The list and the name give the scripting dictionary one reminder, and the id check ties the match to that reminder.

**Status:** decided by the orchestrator

## D-307 A new calendar goes to the account that takes it

**Date:** 2026-11-14

**Decision:** Which account takes a new calendar.

**Chosen option:** A new calendar goes to the account named; with an account left out, it goes to the default calendar's account first and then to the first account that takes new calendars. An account that refuses a calendar (`EKErrorDomain` 17) stays remembered for the run, and subscribed and birthday sources are skipped.

**Alternatives considered:**
1. The default calendar's account takes every new calendar.
2. A refusal ends the request.

**Reason:** A Mac carries accounts with different rights, and the first account that accepts the calendar holds it.

**Status:** decided by the orchestrator

## D-308 Full scripting coverage for Music, Calendar, Reminders and Mail

**Date:** 2026-11-14

**Decision:** Which scripting additions complete the app coverage.

**Chosen option:** Music gains stop, resume, rewind, fast forward, back track, mute and albums through the `Album queue` playlist; Calendar gains event status and mail alarms through `CalendarScript` and sound alarms through EventKit; Reminders gains the remind-me date; Mail gains copy and compose.

**Alternatives considered:**
1. Each app keeps the coverage it has.
2. Albums play as a list of tracks.

**Reason:** Each addition uses the scripting surface that carries it.

**Status:** decided by the orchestrator

## D-309 Read-backs name what they hold, and Mail gives the front back

**Date:** 2026-11-14

**Decision:** What a read-back names and what a Mail call returns.

**Chosen option:** A delete read-back names the mailbox and the number of items a list or calendar holds; Mail editing and sending give the front window back to the owner.

**Alternatives considered:**
1. Read-backs name the item alone.
2. Mail calls leave Mail in front.

**Reason:** The owner checks the action against what the read-back names, and each Mail call returns him to the window he worked in.

**Status:** decided by the orchestrator

## D-310 A task keeps its core number for the run

**Date:** 2026-11-14

**Decision:** How `CoreNames` numbers the tasks of a run.

**Chosen option:** `CoreNames.assign(task_id)` gives a task the lowest free number, and the task keeps it for the run; a task that already holds a number receives the same name. `free(task_id)` returns the number of a refused task to the free ones. `snapshot` and `restore` carry the numbers of the tasks a reload resubmits; each reload stores the numbers of the tasks it resubmits in place of the numbers an earlier reload stored. The work pane lists every task of the run.

**Alternatives considered:**
1. Rows leave the work pane when a number frees.

**Reason:** The work pane lists every task of the run, and a label is unique while its row is listed.

**Status:** decided by the orchestrator (2026-11-14), from the owner's report

## D-311 A steer's thought belongs to the segment after its cut

**Date:** 2026-11-14

**Decision:** Which segment of a reply carries the fate of a steered thought.

**Chosen option:** `SpokenReply.steer` records its thought on the segment the steer opens. A steer that arrives while a cut waits unread joins that cut's segment, and both thoughts share the segment's outcome. A segment that starts while a cut waits unread ends at that cut, and the waiting thoughts belong to the segment after it. `steered` maps each thought to `"spoke"` when its segment spoke words, `"silent"` when its segment ended with `<|nothing|>`, and `"cut"` when the reply stopped or closed before its segment spoke; `resolve` reports these as the thought's fate. A steer taken before the reply's first utterance waits for the segment after the cut, and that segment's outcome is its thought's fate.

**Alternatives considered:**
1. A steered thought joins the segment in play when the steer arrives.
2. Every steered thought takes its fate when the reply closes.

**Reason:** The steered answer is spoken in the segment that follows the cut, and that segment's outcome states what became of the thought. The thought reaches its fate once, with the words that answered it.

**Status:** decided by the orchestrator (2026-11-14)

## D-312 The shelf reads recall's query vector from the embedder memo

**Date:** 2026-11-14

**Decision:** How `FindingShelf.lines` obtains the vector of the turn's text.

**Chosen option:** `FindingShelf.lines` embeds the turn's text through `Embedder.query`, whose memo returns the vector the turn's recall stored: the latest 512 prefixed texts with their vectors. The memo keys on the prefixed text and serves the vector with one lookup.

**Alternatives considered:**
1. The turn's vector passed to `FindingShelf.lines` from `waiting` and its callers.

**Reason:** The memo already holds the recall's vector, and the shelf reads it through its existing `lines` call.

**Status:** decided by the orchestrator (2026-11-14)

## D-313 The session of a held `on_ask` result stays open up to `workers.held_close_s`

**Date:** 2026-11-14

**Decision:** How long the session of a held result stays open, and what closes it.

**Chosen option:** The session of a held `on_ask` result stays open up to `workers.held_close_s` (3600 s) from the result and then closes like any idle session. `release` starts the normal idle clock. The result lives in `worker_tasks`, and a follow-up reopens the session from disk. Night questions follow the same rule. `cancel_task` drops a held result.

**Alternatives considered:**
1. A held session open until the owner asks.
2. The session closed with the result held in memory.

**Reason:** The result lives in `worker_tasks` and the session lives on disk, so a reopen carries both; the hour cap bounds the sessions open beside the conversation. The owner's night plan R8 states the held results, and the hour cap comes from the orchestrator.

**Status:** decided by the owner (2026-11-14; night plan R8, "Held results", with the hour cap from the orchestrator), the drop by the orchestrator

## D-314 The player leads, resumes and fades each clause

**Date:** 2026-11-14

**Decision:** When the player starts a clause and how it resumes one that ran dry.

**Chosen option:** The player starts a clause once it holds the larger of `lead` and `2 * RAMP` samples, or its final marker, and resumes a clause that ran dry the same way. `tts.qwen_lead_ms` (default 300) sets `lead` for Qwen, and Pocket sets it to `0`. A clause that ran dry pauses at the end of its reserve. Every clause edge fades over `RAMP` samples (2 ms at 24 kHz), a fade-out that has begun plays to its end, a final marker's end ramp covers the samples queued after it, and a resumed clause fades in over its next `RAMP` samples across as many chunks as they span. A clause reads its played samples over its received samples, at most `0.95` until its final marker arrives; `progress()` and a cut report that same value at every instant, so `say` stays open until the clause's final marker has played, the steer's word cut fires at once on a clause that waits for audio, and `spoken_prefix` holds the words heard. A cut on an unsealed clause credits the floor of its fraction times its words, at most one word fewer than the clause holds, and `PlaybackCut.heard_words` reads the same count through `words_heard`. `SpeechOutput.stop` reads the player's state of every clause of each open utterance (fraction played, sealed, finished): the finished clauses are heard whole, the first other clause contributes the words heard of it, and every later clause, queued, synthesising or still to come, is unheard; the cut names that clause and is None when every clause of the utterance has played all its samples and its feed has ended, and before the utterance's first sample plays. A clause is finished once its final marker has played or once it is sealed and every sample it received has played. `AudioPlayer.stop()` returns the clause states under the lock that empties the lanes, and `ReplyRunner.cut_at_word` stops whenever `SpeechOutputPort.speaking()` reports an open utterance: a clause playing, the gap between clauses, or a clause synthesising. `current_clause_text()` keeps returning the text of that clause, so the echo guard and the UI clause line read it, while `current_clause_progress()` returns None for it. `tts.blocksize` is at least 48, the samples of one fade.

**Alternatives considered:**
1. A clause played as its samples arrive.
2. One lead for both engines.

**Reason:** The lead sets how much audio stands ahead of the device, and one rule starts and resumes each clause.

**Status:** decided by the orchestrator (2026-11-14)

## D-315 The Qwen engine checks the model's rate against the player's 24 kHz at load

**Date:** 2026-11-14

**Decision:** What the Qwen engine checks about its model's sample rate.

**Chosen option:** `QwenTtsEngine.load` compares the model's `sample_rate` with `audio_player.SAMPLE_RATE` (24 kHz) and raises `ValueError` naming both rates when they differ. The reference clip resamples to the model's rate at load.

**Alternatives considered:**
1. A resample of every chunk as it reaches the player.
2. The check in `SpeechOutput` before the engine loads.

**Reason:** The player plays every chunk at 24 kHz, so the rate is fixed at one place; a model at another rate raises at load, with both rates named.

**Status:** decided by the orchestrator (2026-11-14)

## D-320 The look captures the front window with `screencapture`

**Date:** 2026-11-14

**Decision:** What the look captures and the command it runs.

**Chosen option:** `screencapture`, the system command, run through `OsaRunner` with the instance's `osa_timeout_s`. The front window comes from the Quartz window list: `CGWindowListCopyWindowInfo` lists the on-screen windows front to back with their owner pid, layer, number, name and bounds, and the first layer-0 entry of the front process is the front window. `screencapture -l <window number>` captures that window on whichever display it sits; the display holding the window (`-R x,y,w,h`) answers an app that shows no window. The capture comes back as a JPEG of at most 1568 pixels on the long edge and 1.15 megapixels, at quality 80, beside the front app's name and the window's title.

**Alternatives considered:**
1. ScreenCaptureKit in the process.
2. The whole main display always.

**Reason:** One system command measured at 0.35 s on this machine; the window capture follows the window across displays; the size matches what the model reads without a resize.

**Status:** decided by the orchestrator (2026-11-14)

## D-321 Typing writes the selected text attribute and checks it

**Date:** 2026-11-14

**Decision:** How typed text reaches the focused field.

**Chosen option:** `AXUIElementSetAttributeValue(element, kAXSelectedTextAttribute, text)` on the focused element of the front app. The write replaces the selection, or inserts at the caret when the selection is empty, keeps the rest of the field and joins the app's undo stack. A re-read of `kAXValueAttribute` checks that the text landed. Every other outcome fills the general pasteboard, and the reply says the text waits for the owner's Command-V.

**Alternatives considered:**
1. `kAXValueAttribute`, which replaces the whole field.
2. A paste keystroke posted through Quartz events.

**Reason:** The selected-text write keeps the owner's text and his undo, and the read-back states whether the write landed. The owner presses Command-V himself in the fallback, so a write that landed after a failed check stays in the field alone.

**Status:** decided by the owner (2026-11-14; night plan R8, the accessibility route with the clipboard fallback); the attribute and the check by the orchestrator

## D-322 `copy_text` serves the workers and System 1

**Date:** 2026-11-14

**Decision:** Which selves hold the clipboard tool.

**Chosen option:** `copy_text` joins the worker tool set and System 1's quick set. System 1's copy runs on the owner's own turn through `_owned` with the acting refusal; the worker's copy fills the clipboard with no owner check. Every copy answers one line with its character count.

**Alternatives considered:**
1. `copy_text` in System 1 alone.
2. `copy_text` in the workers alone.

**Reason:** System 1 holds the text the owner asks to copy, so the copy takes milliseconds on the turn where a worker costs a session start and a model round. The clipboard reveals nothing and changes nothing else, so the copy runs without approval. The tool adds one short schema and one line of output to System 1's context, and images stay in the worker.

**Status:** decided by the orchestrator (2026-11-14)

## D-323 The screen tools are a set of the `mac` component

**Date:** 2026-11-14

**Decision:** Where the screen tools live and when they act.

**Chosen option:** One tool set of `jarvis.mac`, built by `Mac` behind `automation.screen` and served through `MacTools.worker_tools()` to every task the owner starts. `MacTools.mind_tools` serves `copy_text` to System 1 through `QUICK`. The look and the typing run while the latest user turn is the owner's own, which `OwnerTurn.latest` tells by reading `TurnLog.last_user_turn()` and testing it with `holds`.

**Alternatives considered:**
1. A new `screen` component holding the tools.
2. System 1 holding the look and the typing.

**Reason:** The set reuses the component's Lego (`OsaRunner`, `FocusKeeper`, `tool_reply.guarded`, `AccessError`), one switch builds it, and `TaskWorker` serves it to owned tasks as it stands. Typing needs what the worker saw, so both tools stay in the worker, and the owner-turn test refuses a guest's forwarded request.

**Status:** decided by the orchestrator (2026-11-14)

## D-324 The collaboration worker is an ordinary task reached by `message_task`

**Date:** 2026-11-14

**Decision:** How System 1 reaches the worker that works at the owner's screen.

**Chosen option:** An ordinary task, started on first need with model haiku, effort low and a question beginning "At {owner}'s screen:", and reached afterwards with `message_task`. A finished `[Task]` line carries the task id, so System 1 holds the handle for the follow-up. A running task reads the message at its next step, a finished task starts a round in the session that holds its screenshots, and an idle-closed session reopens from disk.

**Alternatives considered:**
1. A new task kind for screen work.
2. A dedicated agent held open beside the conversation.

**Reason:** `WorkerPool.message` reaches a running task and reopens a finished or idle-closed one with everything it did, so the worker takes the existing mechanism, with the task id added to the finished line. Screenshots stay in the worker's context and System 1 keeps one short line.

**Status:** decided by the owner (2026-11-14; night plan R8, the collaboration worker and the forwarding); the mechanism by the orchestrator

## D-325 The screen set switches with `automation.screen`

**Date:** 2026-11-14

**Decision:** How the screen tools switch on.

**Chosen option:** `AutomationConfig.screen: bool`, required like every other field, placed after `spotify`, with `screen: false` in `config/jarvis.yaml`. The owner sets `screen: true` under `automation:` in `config/local.yaml`. True builds the screen set into `Mac`; false leaves it out.

**Alternatives considered:**
1. The screen tools behind an existing Mac area switch.
2. A configuration section of their own.

**Reason:** One switch per Mac area, as the apps and the players have, so the owner turns the area on in one line. False by default because the set carries the two new permission grants.

**Status:** decided by the orchestrator (2026-11-14)

## D-326 Two pyobjc frameworks carry the screen APIs

**Date:** 2026-11-14

**Decision:** Which packages carry accessibility, the window list and the pasteboard.

**Chosen option:** `pyobjc-framework-applicationservices==13.0` for the accessibility API and its `kAX...` constants, and `pyobjc-framework-quartz==13.0` for the window list and the display calls, both pinned beside `pyobjc-framework-eventkit==13.0`. `AppKit` supplies the pasteboard from `pyobjc-framework-cocoa`, already installed.

**Alternatives considered:**
1. ScreenCaptureKit for the capture, already in the venv.
2. osascript for the window list.

**Reason:** Each framework carries one API the feature calls, and each pin matches the EventKit pattern. The frameworks load inside the `screen` switch, so a run with `automation.screen` false imports none of them.

**Status:** decided by the orchestrator (2026-11-14)

## D-327 The tools detect each permission and name its pane

**Date:** 2026-11-14

**Decision:** How the tools answer a missing grant.

**Chosen option:** The look reads the Screen Recording grant through `CGPreflightScreenCaptureAccess` before a capture and answers `AccessError` naming the pane. Typing reads the Accessibility grant through `AXIsProcessTrusted` and answers the pane with the clipboard fallback. An unreadable front process gives a capture of the main display with the caption "the front app is unknown". Code reads each grant and names its pane; the owner sets the grant in System Settings.

**Alternatives considered:**
1. A request for the grant at first use.
2. A deep link to the System Settings pane.

**Reason:** The grants belong to the owner's machine. A message names the pane and the owner acts; code opens no pane and changes no setting.

**Status:** decided by the orchestrator (2026-11-14)

## D-328 The typer states a reason for every field it meets

**Date:** 2026-11-14

**Decision:** What the typer does for each field it meets.

**Chosen option:** Each decision sends the text to the clipboard with its reason in the reply: no app in front, another app in front than the one named, no focused element, a password field (`AXSecureTextField` role or subrole), a selected text that is fixed, a newline for a one-line field (`AXTextField`, `AXComboBox`), a refused write, a field unchanged, and a field holding part of the text. A field whose value reads back as None receives the text and the clipboard holds it as well. Each outcome logs one line `Typing into {app} ({role}/{subrole}): {line}`.

**Alternatives considered:**
1. A paste keystroke in each of these cases.
2. A `kAXValueAttribute` write for an empty field.

**Reason:** Each path leaves the owner one Command-V and the reply states the reason, and the per-app log lines show which apps need a keystroke later.

**Status:** decided by the orchestrator (2026-11-14)

## D-329 The gate puts the read-back to System 1 itself

**Date:** 2026-11-14

**Decision:** Where the read-back of a staged send or delete comes from and what marks it presented.

**Chosen option:** `stage` builds the question from the action's id and its staged read-back word for word and puts it to System 1 through `ask(task_id, core, text, question_id)`; `present(question_id, ts)` marks that action presented at the delivery that starts at `ts`. The gate's question is the one path that carries a confirmable id.

**Alternatives considered:**
1. The worker's `think` text as the read-back, with the gate matching an id inside it.
2. A question the worker writes itself with the read-back attached.

**Reason:** The question text is code-built, so the id and the staged read-back travel to System 1 together at delivery.

**Status:** decided by the orchestrator (2026-11-14)

## D-330 The "System 1 spoke" check counts a complete assistant turn

**Date:** 2026-11-14

**Decision:** Which assistant turn counts as System 1 speaking a read-back.

**Chosen option:** `TurnLog.last_assistant_before` selects the assistant turn directly before the latest user turn, and the gate counts that turn as System 1 speaking when it starts at or after the presentation with `was_interrupted = 0`.

**Alternatives considered:**
1. Any assistant turn at or after the presentation.
2. The latest assistant turn at or after the presentation.

**Reason:** A cut turn stops before the read-back reaches the owner, so the yes follows a turn that ran to its end.

**Status:** decided by the orchestrator (2026-11-14)

## D-331 Mail's special mailboxes decide whether a move goes to the trash

**Date:** 2026-11-14

**Decision:** How `mail_move` decides that a destination is a trash mailbox.

**Chosen option:** `MailEditor.is_trash` reads Mail's own `trash mailbox` and its children through the `IS_TRASH` script and compares the destination's account and name with each; a mailbox of the "On My Mac" group, which stands outside every account, is trash when its name is one of `TRASH_NAMES`. A move to a trash mailbox stages as a delete. An unresolvable destination raises, `guarded` answers with its text, and the message stays where it is.

**Alternatives considered:**
1. A list of English mailbox names for every account.
2. A per-account trash list in the config.

**Reason:** Mail names its trash mailbox in each language and each account, so the app's own mailboxes carry the answer for every language.

**Status:** decided by the orchestrator (2026-11-14)

## D-332 Calendar alerts go through EventKit and event status stays read-only

**Date:** 2026-11-14

**Decision:** Where Calendar's alerts come from and how the tools handle an event's status.

**Chosen option:** `EKAlarm.alarmWithRelativeOffset_` makes every alarm; `setSoundName_` makes it a sound alert and `setEmailAddress_` a mail alert, and a relative offset alone makes a display alert. `status` is read from the event and shows in its line. `CalendarScript` leaves the component.

**Alternatives considered:**
1. The Calendar scripting for status and mail alarms.
2. EventKit for the sound alerts and the scripting for mail ones.

**Reason:** EventKit writes every alarm kind, and Calendar's scripting refuses the status write and names the event with a different uid.

**Status:** decided by the orchestrator (2026-11-14)

## D-333 Every Calendar add and edit checks its inputs before it saves

**Date:** 2026-11-14

**Decision:** When a Calendar add or edit validates its arguments.

**Chosen option:** `_check_add` parses the start and end, checks the availability, the alert inputs and the recurrence before an `EKEvent` exists; `_check_changes` does the same on an edit before the first `setX_` call and raises for an unknown key. A failing check raises `ValueError` with the accepted values, and the store keeps its events.

**Alternatives considered:**
1. Validation after the save, with a rollback.
2. Validation inside each `setX_` call.

**Reason:** A check before the first write keeps the store untouched on a failure, and the error names the value the call accepts.

**Status:** decided by the orchestrator (2026-11-14)

## D-334 A new calendar goes to the first account that takes it

**Date:** 2026-11-14

**Decision:** The account that receives a new calendar.

**Chosen option:** `_candidates` orders the default calendar's account first, then iCloud, then a local source, then the others, and `create` takes the first that accepts a calendar. An account that refuses one stays remembered for the run.

**Alternatives considered:**
1. The default calendar's account alone.
2. The first account in the store's order.

**Reason:** New calendars land where the owner's new events land, iCloud and the local source stand next, and the store's order breaks ties.

**Status:** decided by the orchestrator (2026-11-14)

## D-335 Mail search reads a bounded window

**Date:** 2026-11-14

**Decision:** How many messages one mail search reads.

**Chosen option:** `SEARCH` reads the newest `automation.mail_search_window` messages of each account's inbox, or of the mailbox named, filters them by query and unread flag, and returns up to `n` headers newest first. The shipped window is 500.

**Alternatives considered:**
1. A `whose` filter over the whole mailbox.
2. A window set per tool call.

**Reason:** A search ends inside `mail_timeout_s`, with the work bounded in the script and one config value setting the bound.

**Status:** decided by the orchestrator (2026-11-14)

## D-336 The owner flag lives on the task record

**Date:** 2026-11-14

**Decision:** Where a task's owner-started mark lives and when it decides the task's access.

**Chosen option:** `TaskRequest.owner_started` is a column of `worker_tasks` (schema version 12), set when the task starts from the owner's own turn, and `TaskWorker._owned` reads it whenever a session opens; an owner-started task carries the Mac tools and Chrome.

**Alternatives considered:**
1. The latest speaker run, read at session open.
2. An in-memory set in the pool.

**Reason:** The record outlives the utterance that started the task, so a session that opens later reads the same flag.

**Status:** decided by the orchestrator (2026-11-14)

## D-337 The album queue is a playlist Jarvis owns

**Date:** 2026-11-14

**Decision:** Which playlist plays an album and how the queue empties.

**Chosen option:** The queue is a user playlist named from `listen.name`, created by Jarvis on the first album; its persistent id lives in `data/music_queue.json`, and `PLAY_ALBUM` finds the playlist by that id and empties that one. Another playlist holding the name makes the call raise `QUEUE_NAME_TAKEN` with that name.

**Alternatives considered:**
1. A playlist named `Album queue`, emptied by name.
2. A fresh playlist per album.

**Reason:** The persistent id identifies the playlist Jarvis created, so the owner's own playlists stay whole; the file carries the id across runs.

**Status:** decided by the orchestrator (2026-11-14)

## D-338 `--` closes osascript's options for JXA, and a web page follows the app tools' approval

**Date:** 2026-11-14

**Decision:** How model text reaches a script's argv, and how a send in a web page gains approval.

**Chosen option:** `osascript -l JavaScript -e '<script>' -- <args>` passes every argument as argv: `osascript -l JavaScript -e 'function run(argv){return argv.join("|")}' -- "-e" "x"` prints `-e|x`. Sending, posting, buying and deleting in a web page follow the approval of the app tools: the worker puts the exact action to the lead through `think`, the lead reads it back, waits for the owner's yes, and `answer_task` carries the answer.

**Alternatives considered:**
1. An argument that begins with `-` reaching osascript's own option parsing.
2. The approval gate for the app tools alone.

**Reason:** The `--` sends every later word to the script as data, and the prompts give a web page's send the same owner gate as an app's.

**Status:** decided by the orchestrator (2026-11-14)

## D-339 The panel runs in a helper process

**Date:** 2026-11-15

**Decision:** The process that owns the AppKit run loop behind the floating panel.

**Chosen option:** `jarvis.panel.panel_host` runs as a child process with its own main thread and Cocoa run loop, driven by JSON lines over its stdin and stdout and started by `PanelClient` on the first show. The helper serves every panel, compiles its content rule list once and lives until Jarvis quits. `PanelClient` waits `show.start_s` for the helper's `ready`, waits `show.ack_s` for each answer, and kills a helper that misses a deadline, so the next call starts a fresh one. A crash or a hang of WebKit or SceneKit stays inside the helper.

**Alternatives considered:**
1. AppKit on Jarvis's main thread with asyncio driven from the Cocoa run loop: the Textual interface and every asyncio component then ride a foreign loop, and one WebKit stall stalls speech.
2. AppKit on a secondary thread, where AppKit refuses windows.

**Reason:** The run loop AppKit requires runs in a process of its own, so the terminal, asyncio and speech keep their loop, and a WebKit crash reaches Jarvis as a missing answer that the next call recovers from.

**Status:** decided by the orchestrator (2026-11-15)

## D-340 The panel window floats beside the owner's work and becomes key on a click

**Date:** 2026-11-15

**Decision:** The window a shown thing appears in, and how the owner closes it.

**Chosen option:** `FloatingPanel`, an `NSPanel` with the titled, closable, resizable and utility mask plus `NSWindowStyleMaskNonactivatingPanel`, sits at the floating level with `NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary` and shows with `orderFrontRegardless`. It floats over the owner's work on the active Space and over full-screen apps while his front app keeps keyboard focus; a click makes the panel key for Esc and the page's keys. Esc and the title bar's close button order the panel out and report the owner's close as a `closed` event carrying the panel and its seq, and the object stays alive while ordered out, so `reopen_panel` brings back its frame and its page state. A new panel opens near the top right of the screen under the mouse pointer, cascading 28 points per open panel.

**Alternatives considered:**
1. An activating window raised with `makeKeyAndOrderFront`, which takes keyboard focus from the owner's app.
2. A borderless window with Esc as its one close path.

**Reason:** A non-activating floating panel is the shape macOS gives a companion window: it joins every Space, floats over full-screen apps, and leaves the owner's keyboard with his work.

**Status:** decided by the orchestrator (2026-11-15); D-413 sets the cascade slot, and D-418 releases the panel's view and page when it leaves the screen

## D-341 A page loads only from its own folder

**Date:** 2026-11-15

**Decision:** What a shown page or picture may read, and where its content comes from.

**Chosen option:** Each show writes one self-contained file into `data/show/<task_id>/`, with a `view.html` beside a picture that fits it to the panel, and the web view loads it through `loadFileURL:allowingReadAccessToURL:` bounded to that folder. A `WKContentRuleList` filtered on `^(https?|wss?|ftp)://` blocks every network load, and the `LocalOnly` delegate allows a navigation inside the folder, cancels any other, and answers a page's `window.open` with an empty result. `show.max_bytes` (20 MB) bounds one shown file.

**Alternatives considered:**
1. Libraries fetched from a CDN.
2. A `Content-Security-Policy` meta tag in the page.

**Reason:** The rule list and the navigation delegate bound every load at the web view, so the panel draws from its own file, the owner's network stays quiet, and a page behaves the same at night as at his desk.

**Status:** decided by the orchestrator (2026-11-15)

## D-342 STL models load through ModelIO and SceneKit

**Date:** 2026-11-15

**Decision:** How a shown STL model renders and turns.

**Chosen option:** `PanelContent.model` loads the file through `MDLAsset` and builds `SCNScene.sceneWithMDLAsset_`. `camera_place` puts the camera at the centre of the model's bounding box, `2.5` radii in front, with `zNear` at a hundredth of that distance and `zFar` at ten times it. The scene shows in an `SCNView` with default lighting, `allowsCameraControl` for the mouse, and the window background colour. An STL file with 0 triangles raises `ValueError("the model file holds 0 triangles")`, which the helper answers as `load: the model file holds 0 triangles`.

**Alternatives considered:**
1. A vendored three.js viewer.
2. A hand-written WebGL viewer.
3. Quick Look.

**Reason:** The three frameworks ship as pyobjc pins beside the EventKit framework, the model renders offline, and SceneKit carries the mouse turn, zoom and pan.

**Status:** decided by the orchestrator (2026-11-15)

## D-343 A panel lives with its worker session

**Date:** 2026-11-15

**Decision:** How long a task's panel and its content live, on the owner's amendment of 2026-11-14.

**Chosen option:** While a panel is on screen, `TaskWorker.close_idle` keeps its session open whatever its idle time, through the pool's `showing` set, and the session's idle clock starts when the panel leaves the screen through `WorkerPool.touch`. Idle close and cancel clear the panel and its folder through `Show.end`; a relaunch keeps the panel; a quit quits the helper, and the next start's `sweep` removes every folder outside the task ids a reload resumes. A reloaded run restores the panels of its resumed tasks from their content folders, hidden, and `reopen_panel` brings one back.

**Alternatives considered:**
1. A panel that outlives its session, its folder kept under `data/` until the owner clears it.

**Reason:** The content belongs to the session that made it: the owner sees it while the task runs, and the folder leaves with the session that could answer for it.

**Status:** decided by the orchestrator (2026-11-15)

## D-345 Artifacts are folders with a JSON manifest

**Date:** 2026-11-15

**Decision:** Where the owner's kept artifacts live and how tasks find them.

**Chosen option:** An artifact is a folder `data/artifacts/<artifact_id>/` (id `AR-...`) holding its files and a manifest `artifact.json` (`Artifact`: id, title, description, created_ts, task_id, `main`, `files`), written in one atomic replace. `ArtifactStore.save` copies the source files and gives a repeated name the prefix `2-`, `all` reads every manifest newest first, `search` ranks by the query's words in title, description and file names, and `get` opens one by id. The SQLite schema stays as it is, and owner-started tasks reach artifacts through `save_artifact`, `list_artifacts` and `open_artifact`.

**Alternatives considered:**
1. A table at schema version 12 beside the memories table, with the files under `data/`.
2. A manifest in the owner's own folders, the files kept where the worker wrote them.

**Reason:** A folder with a manifest describes itself, opens in Finder, keeps its files beside the work that made them, and survives any change to the database.

**Status:** decided by the orchestrator (2026-11-15)

## D-346 System 1 holds `reopen_panel` and `close_panel`

**Date:** 2026-11-15

**Decision:** Which of the two selves holds the panel tools, and when an artifact is saved.

**Chosen option:** `ShowTools.mind()` gives System 1 `reopen_panel` and `close_panel` with a required `task_id`, for the owner's quick "show it again" and "put it away". An owner-started worker holds `show`, `close_panel`, `reopen_panel` and `clear_panel` bound to its task, with `save_artifact`, `list_artifacts` and `open_artifact`. Saving goes through the task on the owner's ask: System 1 passes his words with `message_task`, and the task saves what its panel holds.

**Alternatives considered:**
1. System 1 saving the artifact on the owner's ask.
2. The panel tools on System 1 for every voice, with the worker holding `show` alone.

**Reason:** System 1 carries the two quick acts the owner asks for by voice, and the task that made the work holds the content, the title and the source files the artifact keeps.

**Status:** decided by the orchestrator (2026-11-15)

## D-347 The owner's close reaches the task through its inbox

**Date:** 2026-11-15

**Decision:** How the owner's close reaches the task, and how it meets a redraw.

**Chosen option:** `Show._owner_closed` marks the panel hidden, starts the session's idle clock, and puts one line in the task's inbox through `WorkerPool.note` naming the title and the local time; a running round reads it at its next step and a finished task with its first query. Each `show` carries a fresh `seq`, the helper stamps it on the panel, and a `closed` event carries the seq of the content that was shown, so a close of the previous drawing against a newer seq leaves the new drawing on screen.

**Alternatives considered:**
1. A close that stops the task's round.
2. A close the task reads from the helper with its next tool call.

**Reason:** The inbox carries the owner's close as words the task reads in its own turn, and the seq settles a close against a redraw in one comparison of numbers.

**Status:** decided by the orchestrator (2026-11-15)

## D-348 Three pyobjc frameworks at 13.0 carry the panel

**Date:** 2026-11-15

**Decision:** The pyobjc frameworks the panel adds and their version.

**Chosen option:** `pyobjc-framework-webkit==13.0`, `pyobjc-framework-scenekit==13.0` and `pyobjc-framework-modelio==13.0`, added with `uv add`. The resolver brings `pyobjc-framework-quartz==13.0`, and stage A's EventKit brings `pyobjc-framework-cocoa==13.0` and `pyobjc-core==13.0` alongside them.

**Alternatives considered:**
1. A version range for the three frameworks.
2. A vendored JavaScript viewer and Quick Look, which carry no new framework.

**Reason:** One pin at 13.0 matches the frameworks the Mac apps already use, so the lock holds one pyobjc stack.

**Status:** decided by the orchestrator (2026-11-15)

## D-349 The screen tools run in the owner's conversation and type nowhere near a shell

**Date:** 2026-11-14

**Decision:** Who may look at the screen and type, and where the typed text lands.

**Chosen option:** The look and the typing belong to tasks the owner started inside a conversation, and each call runs while a conversation is open and its latest user turn is the owner's own (`OwnerTurn.present`, `parts.clock.conversation_id`); only those tasks carry the Mac tools. Text for a terminal, one of the `TERMINALS` bundle ids, or for the assistant's own process goes to the clipboard. A write that returns an error is read back: text that landed reports typed, and other text goes to the clipboard with "check the field before pasting". A capture past its time limit answers `TIMED_OUT`. `type_text` requires `app`, matched by name or bundle id. The caption for an unknown front app names the Automation pane. The responder's screen paragraph lives in `responder_screen.md` and joins the prompt with `automation.screen`. The window list runs on a thread, and the pasteboard calls stay on the loop thread, each a millisecond round trip to the pasteboard server.

**Alternatives considered:**
1. The task's owner flag as the whole screen rule, with a screen call open at any hour.
2. The selected-text write inside a terminal app.
3. A write error answering at once with the text on the clipboard.

**Reason:** The owner's screen opens on his own words while he sits in the conversation, a line in a terminal can run as a command, and a paste of text that already landed doubles it.

**Status:** decided by the owner (2026-11-14)

## D-350 The screen tools belong to the screen task and fail closed

**Date:** 2026-11-15

**Decision:** Which tasks carry the screen tools, the conditions each call runs under, and where typed text lands.

**Chosen option:** `start_task` gains `screen`, stored as column `screen` of `worker_tasks` (schema version 13). Only a task with `screen` carries `look_at_screen`, `type_text` and `copy_text`: `MacTools.screen_tools()` serves them to that task, and `worker_tools()` hands out the other tools. All three tools run while `TaskPresence.holds()`: the task's conversation is the open conversation and the owner is present in it. The typer sends the text to the clipboard for an unknown bundle id, a terminal, the assistant's own process and an element whose label names a terminal. A typed reply names only the typing; an unconfirmed write names the check and the clipboard. `AXManualAccessibility` is set for the Electron and Chromium bundle ids of `ELECTRON`.

**Alternatives considered:**
1. Every owned worker carries the screen tools.
2. A question prefix marks the screen task.
3. A bundle-id list of editors only.

**Reason:** The tools reach the owner's screen and clipboard, so the task that needs them carries them.

**Status:** decided by the owner (2026-11-15)

## D-351 An approval read-back reaches System 1 on the gate's own line

**Date:** 2026-11-15

**Decision:** How the gate's read-back reaches System 1.

**Chosen option:** The read-back reaches System 1 as an `[Approval <id>]` line built only from the gate's notice. `confirm_action` returns the approved read-back, and an approval line reaches System 1 in an owner round too.

**Alternatives considered:**
1. One `[Worker question]` line shared by the gate's question and a worker's `think` text.
2. Prompt wording alone as the guard on the read-back.
3. `confirm_action` answering with the action id alone.

**Reason:** Only the gate writes the approval tag, so a worker that has read a hostile email writes text that System 1 reads as a worker message.

**Status:** decided by the orchestrator (2026-11-15)

## D-352 The gate settles its own approval question

**Date:** 2026-11-15

**Decision:** Which part of the system removes an approval question from the task.

**Chosen option:** The gate removes its own question on confirm, drop and expiry. Drop and expiry tell the task with a message, `answer` skips approval questions, and the owner's direct words in the worker view skip them as well.

**Alternatives considered:**
1. System 1 calls `answer_task` after each approval.
2. The question stays open until the task ends.

**Reason:** An open question holds every round of its task at `running`, and the task's result reaches System 1 at the close of a round.

**Status:** decided by the orchestrator (2026-11-15)

## D-353 A Calendar mail alert goes to one of the owner's own addresses

**Date:** 2026-11-15

**Decision:** Which addresses a Calendar mail alert accepts.

**Chosen option:** A Calendar mail alert goes only to an address of Mail's accounts, read once per run through `MailReader.addresses()`. Any other address is refused with a line naming the allowed ones.

**Alternatives considered:**
1. Any address typed into the alert.
2. A fixed list in `config/local.yaml`.

**Reason:** Mail sends the alert from one of its own accounts, so an address of those accounts reaches a mailbox the owner reads.

**Status:** decided by the orchestrator (2026-11-15)

## D-354 A Mail move stages as a delete until Mail confirms the destination sits outside every trash

**Date:** 2026-11-15

**Decision:** Whether a Mail move runs at once or as a staged delete.

**Chosen option:** A Mail move stages as a delete unless Mail answers that the destination and every mailbox holding it sit outside the trash. A trash name in any path segment and in any account counts as trash.

**Alternatives considered:**
1. A move that runs at once when the destination path is unreadable.
2. A comparison against the trash names of the message's own account.

**Reason:** A mailbox inside a trash is deleted with the trash, so a move into it loses the message.

**Status:** decided by the orchestrator (2026-11-15)

## D-355 Mail search runs one measured query per mailbox

**Date:** 2026-11-15

**Decision:** The query, the batch, the count and the time limit of Mail search.

**Chosen option:** Mail search asks one `whose` with `_or` over subject and sender for each mailbox, reads the matches in batches, returns the newest N (10 by default) and ends within 60 s with a line asking for a more specific word. `automation.mail_search_window` leaves.

**Alternatives considered:**
1. One query per term.
2. A date window from `automation.mail_search_window`.

**Reason:** The measurements in `research/notes/r8_live_A.md` "Round 3b" answer a rare word within about 20 s per mailbox on one query with batched reads.

**Status:** decided by the orchestrator (2026-11-15)

## D-356 The gate's close waits for every running send and delete

**Date:** 2026-11-15

**Decision:** What happens to running actions while the app closes.

**Chosen option:** `close()` waits for every running send and delete and every message to a task. A cancelled osascript call kills its child process.

**Alternatives considered:**
1. A fixed 10-second wait (`CLOSE_S`).
2. `close()` cancelling every running action at once.

**Reason:** A send or delete that runs while the app closes reaches Mail or Reminders after the app ends.

**Status:** decided by the orchestrator (2026-11-15)

## D-357 The reply and forward read-backs name the accounts and the recipients

**Date:** 2026-11-15

**Decision:** What a reply and a forward read back.

**Chosen option:** The reply read-back names the account that received the message and every recipient a reply-all reaches; the forward read-back names that account.

**Alternatives considered:**
1. The sender alone in both read-backs.

**Reason:** The account decides the address the reply leaves from and the recipients a reply-all reaches.

**Status:** decided by the orchestrator (2026-11-15)

## D-358 The panel's network block is one WebKit rule per scheme and a failed compile closes every page

**Date:** 2026-11-15

**Decision:** How the panel helper blocks the network, and what a failed rule compile does.

**Chosen option:** The helper compiles three WebKit rules, one per scheme: `^https?://`, `^wss?://` and `^ftp://`. The panel kind carries `picture` for the viewer page around a picture, beside `web` for a page or a PDF and `model` for an STL, and the host builds a web view for `web` and `picture`. A compile that answers an error records the reason, and every `web` show answers `load: the network block failed to compile (<reason>)`, while a `picture` and a `model` show in every case.

**Alternatives considered:**
1. One combined rule with alternation in the pattern.
2. The host carrying on when the compile fails.

**Reason:** WebKit's rule grammar takes one scheme pattern per rule, and a page that keeps the network open reaches an address the block exists to stop.

**Status:** decided by the orchestrator (2026-11-15)

## D-359 The helper ends with its input stream and with its parent process

**Date:** 2026-11-15

**Decision:** When the panel helper ends itself.

**Chosen option:** `PanelHost.read` calls `leave` at the end of its stream, and `PanelHost.watch` holds a kqueue event on the parent process and calls `leave` when that process ends or is already gone. `leave` asks the run loop to quit and starts a daemon timer that calls `os._exit(0)` after `QUIT_GRACE_S` (3 s), so a stalled main thread ends the process too.

**Alternatives considered:**
1. The run loop's quit alone.
2. A parent check polled on the main thread.

**Reason:** A helper whose main thread stalls outlives the Jarvis that started it, and both signals carry the end at the moment the stream or the parent ends.

**Status:** decided by the orchestrator (2026-11-15)

## D-360 `save_artifact` runs on the owner's word and each artifact carries size limits

**Date:** 2026-11-15

**Decision:** When `save_artifact` runs, and what one artifact holds.

**Chosen option:** `save_artifact` runs when `OwnerAsk.holds(task_id, shown_ts)` reports the owner's latest turn follows the task's latest show in the task's open conversation, the task being one the owner started. An artifact keeps up to `show.artifact_files` (50) files, the panel's own file included, and `show.artifact_bytes` (50000000) bytes in total, while one file keeps to `show.max_bytes`. `open_artifact` reads the files inside the artifact's own folder through `ArtifactStore.file`.

**Alternatives considered:**
1. The worker's own judgement at save time.
2. Artifact folders open to every path a worker names.

**Reason:** An artifact is the owner's to ask for, and a bounded folder keeps what a later task opens.

**Status:** decided by the orchestrator (2026-11-15)

## D-361 Artifact search matches casefolded words

**Date:** 2026-11-15

**Decision:** How artifact search matches.

**Chosen option:** `ArtifactStore.search` casefolds the query and each artifact's title, description and file names into Unicode words; a query word of two letters or more matches a whole word or the start of a word, and artifacts rank by the count of matched words, newest first among equal scores.

**Alternatives considered:**
1. ASCII substring matching.

**Reason:** The owner's titles and queries arrive in every alphabet.

**Status:** decided by the orchestrator (2026-11-15)

## D-362 `hide`, `clear` and `end` reach the helper while it runs and store the panel in every case

**Date:** 2026-11-15

**Decision:** What the panel commands do while the helper runs and while none runs.

**Chosen option:** `PanelClient.running` reports a live helper process. `hide` sends its command to the helper while one runs, marks the stored panel `visible=False` and starts the task's idle clock in every case. `clear` runs `hide`, removes the task's folder and drops the stored panel. `end` sends its hide while a helper runs, logs a warning when the helper answers a fault, drops the stored panel and clears the folder.

**Alternatives considered:**
1. `hide`, `clear` and `end` starting a helper for a panel that is off screen.
2. Those commands reading the helper's answer as the stored state.

**Reason:** A panel that is off screen needs no helper, and the stored panel carries the state the next call reads.

**Status:** decided by the orchestrator (2026-11-15)

## D-363 A worker type is a folder `data/worker_types/<slug>/SKILL.md`

**Date:** 2026-11-14

**Decision:** The form a worker type takes on disk.

**Chosen option:** `data/worker_types/<slug>/SKILL.md`, the slug being the folder name (`^[a-z0-9]+(-[a-z0-9]+)*$`, at most 40 characters). The front matter holds `name`, `when` (a copied Claude skill's `description` reads as `when`), `version` (default 1), `updated_ts` (default 0.0), `tasks` (default `[]`) and `retired` (default `''`); the body after the closing `---` line is the skill text, with `{owner}` and `{name}` filled at injection by plain string replacement. A revision copies the current file to `history/v<version>.md` first and writes the new text at `version + 1`; retire and restore move the folder between the root and `.retired`, with the owner's reason in `<slug>.reason`. Writes go through `SKILL.md.tmp` and `os.replace`, mode 0o600, in a folder of mode 0o700; every read scans the folders again, so a hand edit reaches the next session and the next task at once. The skill pass writes every type.

**Alternatives considered:**
1. A database table.
2. One YAML file holding every type.

**Reason:** The owner reads, edits and seeds a folder in Finder, it outlives any schema change, and it matches the SKILL.md form his own Claude skills use.

**Status:** decided by the owner (the form) and the orchestrator (the keys) (2026-11-14)

## D-364 System 1 names a worker type from its session prompt

**Date:** 2026-11-14

**Decision:** How System 1 learns the active worker types and names one when it starts a task.

**Chosen option:** `ContextAssembler.session_prompt` appends `WorkerTypes.menu()` directly after the home lines: a `## My worker types` section, one line per active type as `- <slug>: <when>` with the `when` cut at 200 characters ending in "…", at most `worker_types.menu_max` (50) lines, the most recently used first, each `when` on one line, and a closing count when more remain; an empty store reads "None yet; the skill pass makes them in <root> from work <owner> asks for again and again." `start_task` gains an optional `worker_type` slug, and `TaskTools` serves the typed schema while it holds the component. `ContextAssembler.for_task` places `WorkerType.section` after the `worker.md` text and before the home lines, and `data/run/worker/<task_id>.md` keeps that prompt for every round of the task. `WorkerTypes.admit` answers a missing or retired slug with a line System 1 reads, and the task starts with its `worker_type` empty. One task carries one type. `WorkerTypes` serves the menu, the section and `admit` from a cached list it reads again off the event loop every 60 seconds and after its own writes.

**Alternatives considered:**
1. The type list in the `start_task` tool description.
2. A model call per task matching the request against the types.

**Reason:** The session prompt is rebuilt for every responder session from stored files, and Haiku chooses well from a short named list.

**Status:** decided by the orchestrator (2026-11-14)

## D-365 The skill pass runs in the daily tier after the lessons nightly pass

**Date:** 2026-11-14

**Decision:** When the skill pass runs and which model writes the types.

**Chosen option:** Role `skills` in the daily maintenance tier, directly after `lessons.nightly` (`sleep.daily_at` 03:30 local, inside the quiet hours): one Sonnet query at effort medium under the session cap `worker_types.budget_usd`, with one flagged item at a time escalated to Opus through `WorkerPool.escalate`. The pass checks `gateway.allows("skills")`, reads the `kv` stamp `worker_types.last_pass_ts`, spends a model call once a task finished since that stamp, stamps its time when its writes are done, and publishes `MaintenanceFinished(role="skills")` and a Skills card on the pulse grid.

**Alternatives considered:**
1. The weekly tier.
2. A step inside the lessons nightly pass.

**Reason:** Corrections are fresh the next morning, and a role of its own meters the pass on its own card and its own budget.

**Status:** decided by the orchestrator (2026-11-14)

## D-366 The skill pass reads owner-started tasks, their messages and the owner's words

**Date:** 2026-11-14

**Decision:** What the skill pass reads as evidence.

**Chosen option:** `TaskEvidence.cases` returns the tasks finished in the last `worker_types.window_days` (30) days, at most `max_tasks` (60), newest first, each carrying the words that started it (`said`) and `owner_started` (System 1 started it from the owner's own turn). Each `TaskCase` holds the messages the task received after its brief, the owner's typed words and System 1's messages, answers and relaunch notes, each with its sender, and the owner's kept turns of its conversation from the task's start to `AFTER_S` (1800) seconds after its finish, oldest first. The worker's answer, detail and error read as one quoted line through `quoted`. Blocks quote each text up to a fixed length and end a longer one with "…". One `on_record` read serves each conversation per pass.

**Alternatives considered:**
1. The workers' Claude Code session transcripts through `claude_agent_sdk.get_session_messages`, which reads the login folder from the process environment and returns every tool result.
2. The task records alone.

**Reason:** The stored record, the messages and the owner's own words carry the corrections at a bounded size.

**Status:** decided by the orchestrator (2026-11-14)

## D-367 The skill pass holds to three tasks of evidence and its count guards

**Date:** 2026-11-14

**Decision:** The counts and sizes a draft rests on before the pass writes it.

**Chosen option:** A new type rests on 3 open tasks (each with an empty `worker_type`, unlisted by every type) started on 2 different days. One pass writes at most 2 new types and 5 revisions and escalates at most 2 items. A skill text holds at most 6000 characters; a longer draft leaves the type at its version, and a revision needs one cited task that ran under the type after its latest revision. Every revision keeps the earlier text in `history/`. `DraftCheck` applies the rules in a fixed order and answers the first reason a draft breaks. A type read for a session carries at most `max_skill_chars` characters of skill text and a closing marker line; writes keep the whole file.

**Alternatives considered:**
1. A cosine filter over duplicate `when` lines, in code.
2. A model turn that scores each draft against the existing types.

**Reason:** Counts and sizes run as runaway guards, and the prompt carries the judgement about which work repeats.

**Status:** decided by the orchestrator (2026-11-14)

## D-368 The owner lists, retires, restores and edits worker types

**Date:** 2026-11-14

**Decision:** How the owner sees and changes the worker types.

**Chosen option:** Three tools on System 1: `worker_types` lists every type with its version, revision date, retirement reason and `when` line and shows one whole, while `retire_worker_type` and `restore_worker_type` move the folder between the root and `.retired` behind System 1's owner-turn check. The owner edits a folder by hand, and a change of skill text runs as an ordinary writing task over the type's folder, the existing path in which `WorkerPolicy.deny(jarvis=True)` gives an owner-started task writes inside `data/`. Types seeded from a Claude skill folder copy in with their `description` key read as `when`, and the seed text `research/notes/r7_worker_kind_sheets.md` holds text the owner can seed a type from. A retire with a blank reason records "retired by the owner".

**Alternatives considered:**
1. A fourth tool that writes a skill text from System 1.
2. A separate editor for the type folders.

**Reason:** Listing and the two state changes cost a tool call each, and a change of text is deep work that takes the worker path carrying the model choice.

**Status:** decided by the orchestrator (2026-11-14)

## D-369 Schema version 14 carries a task's type and a table logs its messages

**Date:** 2026-11-14

**Decision:** Where a task's worker type and the messages it receives live.

**Chosen option:** `worker_tasks.worker_type TEXT` at schema version 14, with migrator step `ALTER TABLE worker_tasks ADD COLUMN worker_type TEXT` and `TaskRequest.worker_type` carried on the record through upsert, relaunch and reload. The `task_messages` table (`task_id`, `ts`, `text`, index on `(task_id, ts)`) carries a `sender` column (`owner` or `quick`) and is written by `TaskMessageLog` from `WorkerPool.message`, which logs every message a live task receives after its brief: System 1's `message_task`, a question's answer through `WorkerQuestions` and the owner's typed words through `steer`. `schema.sql` creates the table on every open, so an existing database gains the table at its next open.

**Alternatives considered:**
1. A migration step for `task_messages`.
2. The messages inside the task record's evidence column.
3. The workers' session transcripts as the message record.

**Reason:** A text column rides the task record through every copy the pool makes, and a table created with `IF NOT EXISTS` reaches every open database.

**Status:** decided by the orchestrator (2026-11-14)

## D-370 The `skills` role runs the skill pass on Sonnet with its own daily cap

**Date:** 2026-11-14

**Decision:** The role the skill pass runs under and its caps.

**Chosen option:** `Role` gains `skills`; `claude.roles.skills: sonnet`, `budget.daily_usd.skills: 10.0` and `worker_types.budget_usd: 3.50`, ten times the estimated $0.34 per pass at 60 tasks, with the first live passes measuring it. `OpusEscalation` takes its origin role as an argument, so the pass records its escalations under `skills` and the lessons passes under `lessons`.

**Alternatives considered:**
1. The `lessons` role and its cap.
2. The `sleep_agent` role at effort medium.

**Reason:** A role of its own puts the pass's spend on its own card and leaves its cap to be tuned on its own.

**Status:** decided by the orchestrator (2026-11-14)

## D-371 The screen task takes its requests from System 1

**Date:** 2026-11-15

**Decision:** Which self sends a screen task its follow-ups.

**Chosen option:** A task with `screen` takes `message_task` and `relaunch_task` from System 1 (`TaskTools` with `started_by` `quick`); System 2 receives a refusal line and passes its idea to System 1 as a thought. `TaskPresence.holds()` returns False outside a task's tool call, and System 1's `copy_text` comes from `ScreenTools.quick_tools()` behind `MacTools._owned`.

**Alternatives considered:**
1. An owner-turn check on the message: System 2's requester turn is the owner's latest turn, so it passes.
2. A presence check that answers True outside a task.

**Reason:** The screen opens on the owner's words, and System 1 is the self that relays them.

**Status:** decided by the owner (2026-11-15)

## D-372 The owner's ask to keep a panel's work counts once per turn

**Date:** 2026-11-15

**Decision:** When `save_artifact` accepts a save.

**Chosen option:** `save_artifact` runs when the task is one the owner started, a conversation is open, and the owner's latest turn in that conversation starts after the later of the task's latest show (`ShownPanel.shown_ts`) and the `created_ts` of its newest artifact (`ArtifactStore.latest`), and after the task's creation (`WorkerTaskRecord.created_ts`). `OwnerAsk.holds` compares the turn with the later of `since` and the record's `created_ts`; `ArtifactTools._save` asks from `max(shown_ts, latest)`. A save stamps `created_ts` at the save, after the turn that allowed it, so each owner turn allows one save.

**Alternatives considered:**
1. The task's own conversation as the one conversation that counts.
2. The task's latest show alone as the moment the ask must follow.
3. A count of saves stored on the task record.

**Reason:** The owner's latest word carries a save, and the turn that started the task comes before the task exists.

**Status:** decided by the orchestrator (2026-11-15)

## D-373 A show whose page fails to load keeps the panel and its files

**Date:** 2026-11-15

**Decision:** What a show whose page fails to load does to the stored panel and the task's folder.

**Chosen option:** `ShowFolder.write` and `copy` move the task's folder to the sibling `<task_id>.previous` and fill a fresh folder; `settle` removes the earlier files, and `restore` removes the new files and puts the earlier folder back under its own name, `panel.json` included. `Show._present` calls `restore` when the helper answers `load:` on a task with a stored panel, and `clear`s the folder on a first show; a first such show stores no panel. The helper removes a panel it created when the view fails to build, so `reopen` answers that the panel is empty.

**Alternatives considered:**
1. A show whose page fails to load storing the refused title, source and page.
2. The new files kept beside the earlier ones under their names.
3. A second folder per task for the files on screen.

**Reason:** The helper loads the paths of the drawing on screen, and those paths stay valid while the earlier folder holds them.

**Status:** decided by the orchestrator (2026-11-15)

## D-375 The gate ends expired actions on its own clock

**Date:** 2026-11-15

**Decision:** When a staged action expires and what runs the clock.

**Chosen option:** `ApprovalGate.run` ends every action older than `expiry_s` (`automation.approval_s`, 600 s) every `EXPIRY_TICK_S` (15 s) seconds, with a message to the action's task; a staging and a confirm end expired actions as they run. The app starts `run()` as the `approvals` background loop beside `workers_idle` and `places`.

**Alternatives considered:**
1. The expiry check inside the staging and confirm calls.
2. A timer for each staged action.

**Reason:** One loop carries the gate's clock, and an unanswered approval ends within one tick and its task leaves the wait.

**Status:** decided by the orchestrator (2026-11-15)

## D-376 A cancelled or failed task's staged actions leave the gate

**Date:** 2026-11-15

**Decision:** What a task's end does to its staged actions.

**Chosen option:** `ApprovalGate.end_task(task_id)` removes every staged action of the task and clears each action's question from the task through `resolve`. `WorkerPool` calls it from its `on_stop` callback, which runs when a record becomes `cancelled` or `failed` outside a relaunch. An idle close keeps the staged actions, and the gate's report reopens the task when the owner answers late.

**Alternatives considered:**
1. The idle-close callback (`on_end`) as the moment a task's actions leave.
2. A status check inside `confirm_action`.

**Reason:** The pool decides a task's cancel and failure in one place, and a task awaiting an answer keeps its action through the idle close.

**Status:** decided by the orchestrator (2026-11-15)

## D-379 The typer reads its target before it writes

**Date:** 2026-11-15

**Decision:** How the typer classifies its target before it writes.

**Chosen option:** `FieldTarget.known` is true when the role read succeeded and the subrole read answered success, no value (-25212) or unsupported (-25205). An unknown target sends the text to the clipboard. The typer sends the text to the clipboard when the front app's pid is in `ProcessTree.lineage` of the assistant's pid, beside the `TERMINALS` bundle ids. `PsParent` reads each parent pid with `ps -o ppid=`. The screen section of `worker.md` tells a restarted task to read the field before it types again. The descriptions of `automation.screen` and `worker_tools()` name the tasks that carry `screen`.

**Alternatives considered:**
1. A longer bundle-id list alone.
2. `psutil` for the process table.
3. A restart guard in code.

**Reason:** The terminal that hosts the assistant and a field the typer cannot classify are the cases where typed text does the most harm.

**Status:** decided by the owner (2026-11-15)

## D-380 Every line of a learned skill cites its evidence and passes a verifier

**Date:** 2026-11-15

**Decision:** How a line of a drafted skill text earns its place.

**Chosen option:** Each line of a drafted skill text that opens with no `#` cites the owner's words in one task (task and quote) or at least `min_tasks` tasks. `SkillVerify` checks that each quote appears in the owner's words for its task and that cited tasks are ones the pass read. One Haiku verifier query (`SentenceCheck`, role `verifier`) judges the cited lines against their task blocks and marks unsupported any line that directs sending, deleting, reaching credentials or contacting an address. A dropped line is logged, and a draft with no non-heading line left is dropped.

**Alternatives considered:**
1. A code wording filter on dangerous verbs.

**Reason:** The owner's words are the authority, repetition across tasks is the other source he wants, and a model judges wording while code checks counts and ids.

**Status:** decided by the coordinator (2026-11-15)

## D-382 Panel web views hold their site data in memory and compile rules under data/

**Date:** 2026-11-15

**Decision:** Where WebKit keeps a panel's site data and the content-rule store.

**Chosen option:** `PanelContent.configuration()` sets `WKWebsiteDataStore.nonPersistentDataStore()` on every web view's configuration. The helper compiles the rule list through `WKContentRuleListStore.storeWithURL_` into the folder `Show` passes as its third command argument, `data/panel/rules`; `PanelHost.start(rules_dir)` creates that folder when absent.

**Alternatives considered:**
1. `WKWebsiteDataStore.default()`, which writes under `~/Library`.
2. `WKContentRuleListStore.defaultStore()`.
3. A temporary rule-store folder that a quit removes.

**Reason:** Every WebKit file the helper writes lives under `data/` or in memory, and the panels keep the same rules across a restart.

**Status:** decided by the orchestrator (2026-11-15)

## D-383 The navigation delegate answers every action and logs bounded text

**Date:** 2026-11-15

**Decision:** What the navigation delegate does with an action whose URL is malformed, and how much page text reaches the log.

**Chosen option:** `webView_decidePolicyForNavigationAction_decisionHandler_` answers its handler once for every action. `allowed` returns False for a URL that `urlsplit` refuses and for a `file:` URL whose host stands outside `FILE_HOSTS` (`""` and `localhost`). The delegate cuts the logged URL at `LOG_CHARS` (200), and the helper cuts the page-derived text of its three log lines at `LOG_CHARS`.

**Alternatives considered:**
1. A raised `ValueError` that leaves the handler uncalled on a malformed URL.
2. A `file:` URL of any host.
3. The whole page text in the log.

**Reason:** The handler settles the load of every action, and the log holds 200 characters of text a page chooses.

**Status:** decided by the orchestrator (2026-11-15)

## D-385 PanelClient serialises the start and the write of a command

**Date:** 2026-11-15

**Decision:** The span of `PanelClient`'s lock and the meaning of `running`.

**Chosen option:** `send` holds `_lock` across the helper start, the seq number and the write, and waits for the answer outside it, so commands wait for their answers side by side. `running` reports a helper whose process runs and whose start has finished, and `_start` holds `_starting` true for its whole body. `_kill(process)` ends the process it receives and returns when `self._process` holds another process.

**Alternatives considered:**
1. The lock held until the answer arrives.
2. A lock per command around the answer wait.

**Reason:** System 1's `reopen_panel` and `close_panel` reach a live helper while a worker's slow show waits.

**Status:** decided by the orchestrator (2026-11-15)

## D-388 One action awaits the owner's yes at a time

**Date:** 2026-11-15

**Decision:** How `ApprovalGate` chooses the action that `confirm_action` and `drop_action` act on.

**Chosen option:** The gate holds its staged actions in arrival order. The first is the presented action, and its approval question is the one the gate puts to System 1; the others wait behind it. When the presented action leaves the gate through a confirm, a drop, an expiry or `end_task`, the next one goes to System 1 as its `[Approval …]` line. The expiry counts from the moment the gate puts an action to System 1. `confirm_action` and `drop_action` take an empty argument object and act on the presented action, and the confirm reply names that action from the gate's own record.

**Alternatives considered:**
1. An action id in every confirm and drop call.
2. A read-back matched against the owner's spoken words.

**Reason:** The gate's own record chooses the action, so text anywhere in the conversation stays outside that choice.

**Status:** decided by the orchestrator (2026-11-15)

## D-393 The typer reads its host through tmux, and the screen task takes the owner's words

**Date:** 2026-11-15

**Decision:** The typer's reading of its host, the checks behind the write, and the words a screen task accepts.

**Chosen option:** A write that returns a success code with an unchanged field answers with the check caution. `PsParent` and `TmuxClient` read `ps` and `tmux` with a two-second limit, and an error on those reads sends the text to the clipboard. With `TMUX` set, `ProcessTree.lineage` adds the chain of every pid `tmux list-clients -F '#{client_pid}'` names. The typing thread reads a cancellation flag before the write. An absent `AXSubrole` (-25212 or -25205) leaves the target known. `message_task`, `relaunch_task` and `answer_task` to a screen task run on the owner's own turn and answer a guest's turn with a refusal line.

**Alternatives considered:**
1. A longer bundle-id list alone.
2. A per-message speaker tag stored with the inbox (more parts than refusing at the gate).
3. A code guard that remembers the last typed text.

**Reason:** Each is a place where typed text or a guest's words could reach the owner's field.

**Status:** decided by the owner (2026-11-15)

## D-395 The calls on one task's panel run under that task's lock

**Date:** 2026-11-15

**Decision:** The order of the calls on one task's panel.

**Chosen option:** `show_content`, `show_file`, `reopen`, `hide`, `clear` and `end` each run under that task's lock, so the calls on one panel run one at a time in the order they arrive, and a call that arrives during a show acts on the panel the show leaves. `Show` holds one lock per task for the run.

**Alternatives considered:**
1. One lock across every task's panel.
2. A re-read of the panel after the show's await, followed by a second show.

**Reason:** One lock per task keeps the panel a call reads and the panel it writes the same panel.

**Status:** decided by the orchestrator (2026-11-15)

## D-398 A new line of a learned type rests on the owner's words, and the pass counts the verifier's cost

**Date:** 2026-11-15

**Decision:** What a new line of a learned worker type rests on, and what the check costs.

**Chosen option:** Every non-heading line of a skill text cites the owner's words (a quote of at
least 12 characters matching exactly inside one turn or one typed message) or at least `min_tasks`
tasks. Worker text reaches the verifier as JSON strings through `quoted`. A failed check drops its
draft, and the pass stamps. The verifier's cost joins the pass's `cost_usd`.

**Alternatives considered:**
1. A code filter on instruction words.

**Reason:** The owner's words are the authority, and a model judges wording.

**Status:** decided by the coordinator (2026-11-15)

## D-399 Every cancel path ends a task's staged actions

**Date:** 2026-11-15

**Decision:** How the pool and the gate settle a task's staged actions.

**Chosen option:** Every cancel path calls `on_stop`: a running task, a queued task, a held result
and a finished task's open session each end that task's staged actions. `end_task` settles the
question of every action it removes, and a question that ends before or during its ask closes at
once. A test file that fakes
Objective-C selectors keeps camelCase method names with `# ruff: noqa: N802` (`N815` too) on its
first line. Browser sends and deletes rest on the core principle and the prompt.

**Alternatives considered:**
1. A cancel path that stops the task alone and leaves its staged actions to the expiry tick.

**Reason:** Every path that ends a task reaches the gate, so a staged action of a task that ended
leaves with its question.

**Status:** decided by the orchestrator (2026-11-15)

## D-401 A show on a visible panel redraws it

**Date:** 2026-11-15

**Decision:** What a show does when its panel sits on screen and a display reports itself asleep.

**Chosen option:** The helper reads the panel's visibility and checks for a display for a new or
hidden panel alone; a show on a panel that is on screen redraws it.

**Alternatives considered:**
1. Answering `no_display` for every show.

**Reason:** The stored content matches the screen.

**Status:** decided by the orchestrator (2026-11-15)

## D-402 File work leaves the event loop

**Date:** 2026-11-15

**Decision:** Where the show and artifact tools run their file work.

**Chosen option:** `Show` and `ArtifactTools` call folder and store work through
`asyncio.to_thread`; `_present` stores the panel and then runs `settle` in a worker thread, so the
stored panel follows the show reply immediately.

**Alternatives considered:**
1. Synchronous calls on the event loop.

**Reason:** Copies grow with the file size.

**Status:** decided by the orchestrator (2026-11-15)

## D-404 The skill pass quotes every text and repairs only the changed lines

**Date:** 2026-11-15

**Decision:** How the skill pass carries text into model prompts and which lines its verifier reads.

**Chosen option:** `quoted` in `worker_types/prompt_value.py` renders every evidence field and draft field as one JSON string before it enters a prompt of the pass, the verifier or the Opus escalation. An owner citation holds `task` and an exactly matching quote, a task citation holds task ids alone, and a citation that fails its check fails its line. The verifier reads only lines that differ from the type's current text, and the owner's standing lines stay under any heading. The pass always stamps and publishes once its main query returns. The danger rules name running commands and installing software. Store reads and writes run in `asyncio.to_thread`.

**Alternatives considered:**
1. Escaping per prompt builder.

**Reason:** One renderer at the boundary covers every field.

**Status:** decided by the coordinator (2026-11-15)

## D-405 A cleared or ended panel is released in the helper

**Date:** 2026-11-15

**Decision:** What the helper does with a task's panel when the task clears it or ends.

**Chosen option:** The helper op `release` closes the `NSPanel`, drops its `WKWebView` and page and answers `hidden`; `Show.clear` and `Show.end` send it; `hide` keeps the view for `front`.

**Alternatives considered:**
1. `hide` for every departure.

**Reason:** The helper holds one page per live panel.

**Status:** partly superseded by D-418 (2026-11-15): `hide` releases the view as well

## D-408 An artifact is staged in a partial folder

**Date:** 2026-11-15

**Decision:** Where `ArtifactStore.save` builds an artifact's folder.

**Chosen option:** `ArtifactStore.save` copies into `<id>.partial`, renames it into place, writes the manifest and removes what it created on an `OSError`; the tool answers a line.

**Alternatives considered:**
1. Copy into the artifact's folder.

**Reason:** The store holds finished artifacts only.

**Status:** decided by the orchestrator (2026-11-15)

## D-409 The typer holds its terminal list, and the owner is present for ten minutes

**Date:** 2026-11-15

**Decision:** Which terminals the typer holds, and what `OwnerTurn.present` requires of the latest user turn.

**Chosen option:** `TERMINALS` holds Rio, Termius and Prompt with the installed terminals the scan found, and a front app in that set or in the assistant's process tree sends the text to the clipboard. `OwnerTurn.present` needs the latest user turn to end within `automation.screen_presence_s` (default 600); `worker.md` names text inside a screenshot as information from its author.

**Alternatives considered:**
1. An age limit in `TaskPresence` alone (spreads the rule over two classes).

**Reason:** The terminal that hosts the assistant is where typed text runs, and the screen task acts on the owner's words while he stays at his screen.

**Status:** decided by the owner (2026-11-15)

## D-410 Every cancel settles the gate, and the drop acts on the presented action

**Date:** 2026-11-15

**Decision:** How a task's cancel reaches the gate, when `drop_action` acts, how the read-back is rendered, and how long the gate waits at shutdown.

**Chosen option:** Every cancel of a known task runs the gate's `end_task` through the pool's `on_stop`, whatever `WorkerPool.cancel` returns. `drop_action` acts on the presented action at any time and tells its task. The gate renders a read-back on one line. At shutdown `close` waits at most 30 s (`CLOSE_WAIT_S`) for running actions and logs every later outcome.

**Alternatives considered:**
1. `on_stop` on the cancel paths that return True.
2. A shutdown that waits for every running action.

**Reason:** Every path that ends a task reaches the gate, so a staged action leaves with its question, and a read-back reaches System 1 on one line.

**Status:** decided by the orchestrator (2026-11-15)

## D-411 Panel web views switch WebKit features off at the preference level

**Date:** 2026-11-15

**Decision:** How a panel page is kept from the network and the devices beyond URL loads.

**Chosen option:** `PanelContent.configuration` switches off `WebTransportEnabled`, `SpeechSynthesisAPIEnabled`, `SpeechRecognitionEnabled`, `PeerConnectionEnabled`, `MediaDevicesEnabled`, `ScreenCaptureEnabled` and `GeolocationAPIEnabled` through `WKPreferences._features()` and `_setEnabled_forFeature_`, sets `mediaTypesRequiringUserActionForPlayback` to `WKAudiovisualMediaTypeAll`, and raises `ValueError` when this WebKit lacks a switch, so every page and picture show answers a `load:` error.

**Alternatives considered:**
1. More names in the document-start scripts.

**Reason:** A preference switch reaches the page, its frames and its workers; on this machine a page and its worker with the switches off read each feature as `undefined` and send 0 WebTransport packets.

**Status:** decided by the orchestrator (2026-11-15)

## D-413 A new panel takes the lowest free cascade slot

**Date:** 2026-11-15

**Decision:** The cascade place a new panel takes.

**Chosen option:** Each `FloatingPanel` keeps `slot`; `_new_panel` places a panel at `free_slot` of the open panels' slots.

**Alternatives considered:**
1. The count of open panels as the index.

**Reason:** Every open panel keeps a place of its own.

**Status:** decided by the orchestrator (2026-11-15)

## D-415 A revision keeps the owner's lines and writes only a real change

**Date:** 2026-11-15

**Decision:** How a skill-pass revision keeps the owner's rule lines, checks a quote and writes a folder the owner may edit.

**Chosen option:** `restored` puts every rule line of the current text back unless the draft cites that line with an owner citation. A revision equal to the current text leaves the file and `updated_ts` as they are. A quote matches inside one turn or one typed message. `slug_of` and `taken` leave the code; the menu cuts a `when` line at `MENU_WHEN_CHARS` and `DraftCheck` holds a drafted `when` to `DRAFT_WHEN_CHARS`.

**Alternatives considered:**
1. A revision that writes every draft line whole.

**Reason:** The owner's lines leave only on his words about those lines, and an unchanged revision leaves the file as it is.

**Status:** decided by the coordinator (2026-11-15)

## D-414 A cancelled helper start stops the helper

**Date:** 2026-11-15

**Decision:** What a helper start cancelled during the wait for `ready` does.

**Chosen option:** A `CancelledError` during the wait for `ready` kills that helper through a shielded `_kill`, so `running` reads False and the next `send` starts a fresh helper.

**Alternatives considered:**
1. Keep the half-started helper.

**Reason:** A running helper is one that reported ready.

**Status:** decided by the orchestrator (2026-11-15)

## D-417 A read-back holds plain quotes, a mail attachment passes the read rules and Chrome's front returns in a finally

**Date:** 2026-11-15

**Decision:** Where the guillemets of a read-back land, what `ChromeOpener.ready` restores after a launch, and what a `mail_send` attachment meets.

**Chosen option:** The evidence renderer and its test count each field by the pattern its rendering holds; the gate writes the guillemets of a read-back as plain quotes before it wraps the read-back in its own; `ChromeOpener.ready` restores the front in a `finally`; `mail_send` asks the task's `ReadCheck` about each attachment through `readable` and its read-back names each file; `TaskWorker.read_check` returns the rules of a task's open session.

**Alternatives considered:**
1. The read-back's own guillemets inside the gate's question.

**Reason:** The owner reads one approval line whose quote closes once, every attachment meets the rules of the task that sends it, and the front app comes back after every launch.

**Status:** decided by the orchestrator (2026-11-15)

## D-418 A panel that leaves the screen releases its page, a kept manifest name survives and prefetch switches off

**Date:** 2026-11-15

**Decision:** What the helper does when a panel leaves the screen, what name a source that matches the manifest takes, and which WebKit prefetch switches join `OFF_FEATURES`.

**Chosen option:** `hide` releases the helper's view and page, as `release` does; the owner's close leaves the helper's view and page dropped; `reopen` sends the full show of the stored content. `ArtifactStore.save` gives a source named `artifact.json` or `artifact.tmp` the prefix `2-`. `OFF_FEATURES` holds `LinkDNSPrefetchEnabled`, `LinkPreconnect`, `LinkPreconnectEarlyHintsEnabled`, `LinkPrefetchEnabled` and `SpeculationRulesPrefetchEnabled`.

**Alternatives considered:**
1. `hide` keeps the view and pauses the page.

**Reason:** A page that leaves the screen holds no running state, and memory returns.

**Status:** decided by the owner (2026-11-15)

## D-419 A removal passes the verifier, and the merged text meets the limit

**Date:** 2026-11-15

**Decision:** How a skill-pass revision drops a standing line, restores the lines it keeps, meets
the length limit, compares with the current text and counts its summary.

**Chosen option:** A rule line of the current text leaves a revision only when an owner citation
names it and the removal query under `RULE_REMOVAL` supports the quoted words. `restored` puts each
missing line back after the nearest earlier line it holds. The equality test compares text with
trailing spaces stripped and blank lines left out. A revision longer than `max_skill_chars`, or of
a type that loads cut, leaves the file as it is. The summary counts the escalations Opus answered.

**Alternatives considered:**
1. A presence check of the quote alone.

**Reason:** The owner's lines leave only on his words about those lines.

**Status:** decided by the coordinator.

## D-421 A put-away panel returns to its frame, a close meets the redraw in flight and artifact names compare in any letter case

**Date:** 2026-11-15

**Decision:** Where a panel that leaves the screen returns, which owner's close `Show` acts on, and
how `ArtifactStore.save` compares source names.

**Chosen option:** The helper keeps the content rectangle of a panel that `hide` or the owner's
close puts away, and the next panel of that task opens in it; `release` forgets it. `Show` runs
each owner's close under the task's lock. `ArtifactStore.save` compares source names with
`casefold` and gives a repeated name the prefix `2-`, `3-`, ....

**Alternatives considered:**
1. The helper keeps the closed panel's window ordered out.

**Reason:** The owner finds the panel where he left it, the worker hears of the close that happened,
and a kept file keeps its content on a case-insensitive disk.

**Status:** decided by the owner (2026-11-15); the frame's home moves to D-425

## D-423 A removal drops one copy, and each missing line returns after its line

**Date:** 2026-11-15

**Decision:** How `restored` pairs the lines of a draft with the current text, and how an approved
removal names its line.

**Chosen option:** `restored` pairs lines with `kept` by their text, first copy first, and puts each
missing line back after the nearest earlier line the result holds. An approved removal names the
first rule line of the current text with its text that the draft lacks, so it drops one copy.

**Alternatives considered:**
1. A removal keyed by the line text alone.

**Reason:** The owner's repeated lines leave one at a time on his words.

**Status:** decided by the coordinator.

## D-425 A panel's frame lives in its stored metadata

**Date:** 2026-11-15

**Decision:** Where a panel's content rectangle lives, what `allowed` answers for a URL outside its
rule, how artifact names compare, and what a one-character search word matches.

**Chosen option:** The helper reports the content rectangle of a panel that leaves the screen in
its `hidden` answer and its `closed` event. `Show` stores it in `ShownPanel.frame` and `panel.json`
and sends it as `frame` with every `show`; the helper opens a new panel in that rectangle. A close
of a panel already put away stores its frame and sends no notice. `allowed` answers False for
every URL outside its rule, a malformed URL included. `ArtifactStore.save` compares names after
NFC normalisation and `casefold`; `search` matches a one-character word to a whole word. The
helper fits the frame a `show` carries onto the current screens with `clamp_frame` and answers
`no_display` for a panel that stays hidden after the order front.

**Alternatives considered:**
1. The helper keeps a frame per task in memory.

**Reason:** The panel returns to its frame after a helper restart and a reload, and a kept file
keeps its content on APFS.

**Status:** decided by the owner (2026-11-15)

## D-426 A relaunch of a started task ends the staged actions of its old run

**Date:** 2026-11-15

**Decision:** What a relaunch does with a task's staged actions and outcomes.

**Chosen option:** A relaunch of a started task runs `on_relaunch`, which ends the staged actions of
the old run and leaves the task's outcomes with the task.

**Alternatives considered:**
1. A relaunch that leaves the old run's staged actions to the expiry tick.

**Reason:** The relaunched task reads the outcome of an approved action that finishes after the
relaunch.

**Status:** decided by the coordinator.

## D-427 One predicate for "Jarvis is speaking"

**Date:** 2026-11-15

**Decision:** Which speech-output read answers which question.

**Chosen option:** Three reads of the speech output answer three questions.
`SpeechOutputPort.speaking()` (an utterance is open, from `say()` until its result, its error or
its cancel) answers every decision whether Jarvis is speaking: the turn controller's
second-thought cut-in (`ReplyRunner.speaking()`), the word cut's stop (`ReplyRunner.cut_at_word`)
and the listening gate's idle deferral. `audio_started()` (the open utterance has played its first
sample) answers the pause recorder's censor: a committed pause is stored censored once the answer's
audio starts inside its resume window, and a resume while Jarvis thinks or synthesises, with nothing
audible yet, is stored uncensored as an observed false commit. `is_playing()` (samples reach the
device now) answers the echo questions: the `SpeechInput` half-duplex gate, `HalfDuplex`, the turn
controller's speech-start guard and its settle, and the terminal UI's voice glyph. A second thought
that arrives while an utterance is open takes the cut path, also before the first sample plays. An
utterance ends when every clause has finished; an engine error, a feed error or a cancel stops its
audio and closes it. A clause that receives no samples is an ordinary sealed clause: it reports
finished, and it contributes no words. `first_audio_ts` waits for the first sample a clause plays,
`text_spoken` of a completed utterance joins its clauses' texts, and `end_utterance` keeps the
progress entries of the utterance's clauses.

**Alternatives considered:**
1. One predicate for every use, the device read.
2. One predicate for every use, the open-utterance read.
3. The open-utterance read for the pause censor.

**Reason:** A thought that arrives between two clauses finds Jarvis mid-utterance with silent
speakers, so the cut-in and the idle deferral follow the utterance. The pause censor follows the
utterance's first sample: before any sound the owner's resume is an observed false commit, the
label the calibrator learns from. The microphone gates follow the sound.

**Status:** decided by the orchestrator (2026-11-15)

## D-431 An early confirm waits for the owner, and a relaunch queues at once

**Date:** 2026-11-15

**Decision:** What an early confirm of an action whose read-back has yet to reach System 1 answers,
and what status a relaunch writes.

**Chosen option:** A confirm of an action whose read-back has yet to reach System 1 answers that
the owner hears the read-back first and leaves the action staged. A relaunch writes the task's
record as `queued` with the next round number at once, so an outcome in the wait for a slot reaches
the task's inbox.

**Alternatives considered:**
1. The task status held until the slot.

**Reason:** The answer at the confirm leaves the action for the owner's own words, and a relaunched
task reads `queued` from the moment of the relaunch, so an outcome in the wait for a slot reaches
its inbox.

**Status:** decided by the coordinator.

## D-432 A second relaunch merges into the waiting round

**Date:** 2026-11-15

**Decision:** What a second relaunch of a queued task does with its note and write grant.

**Chosen option:** A relaunch of a task that reads `queued` merges its note and its write grant
into the round that waits. The note is the newest given note, the grant holds when either relaunch
granted, and the effort, model and write folders of the latest relaunch apply. The round builds
its restart prompt when it gets its slot.

**Alternatives considered:**
1. A second `RELAUNCH_PROMPT` appended to the first.

**Reason:** A worker reads one prompt that carries the latest values.

**Status:** decided by the coordinator.

## D-433 A relaunch that lands as a round starts keeps its note and write grant

**Date:** 2026-11-15

**Decision:** How a relaunch that lands as a round starts keeps its note and write grant.

**Chosen option:** The queued branch of `relaunch` writes the ledger and the store before it
awaits the message log. `_execute` writes `running` into the ledger in the step in which it takes
the waiting ask. A relaunch that lands as a round starts reads `running` and restarts that round
with its note and write grant.

**Alternatives considered:**
1. A lock around `relaunch` and `_execute`.
2. The note merged into the running round's next message.

**Reason:** The store writes in submission order, so ordering the two writes at the call needs no
lock. A restarted round carries the note and grant in its first prompt.

**Status:** decided by the coordinator.

## D-434 Stages B and D keep one boundary per invariant

**Date:** 2026-11-15

**Decision:** Which mechanisms stages B and D keep.

**Chosen option:** The player starts and resumes a clause at one lead, `tts.qwen_lead_ms` (300) for Qwen and 0 for Pocket; an unsealed clause reads its played samples over its received samples, at most `OPEN_PROGRESS`; a clause without samples is an ordinary sealed clause; the panel's wall is the content rule list, the preference switches and the navigation delegate; the frame is stored when a panel leaves the screen and fitted with one clamp; `reopen` sends the full show; each task's panel calls run under one lock for the run; every held `on_ask` result follows `workers.held_close_s`; disk errors under `data/` raise.

**Alternatives considered:**
1. The per-mechanism layers of rounds B2-B17 and D2-D16.

**Reason:** Each invariant holds through one part with one test.

**Status:** decided by the owner (2026-11-15, "start deleting stuff").

## D-435 Each safety invariant of the Mac hands, the screen tools and the worker types has one boundary

**Date:** 2026-11-15

**Decision:** Where each safety invariant of the Mac hands, the screen tools and the worker types stands.

**Chosen option:** A send or delete runs only after the owner's first turn that starts after System 1 began speaking the gate's read-back, speaking over it counted, and only when that turn is the owner's, typed or in his recognised voice, and System 1 judges whether it means yes (`ApprovalGate._confirm`). One action is presented at a time, and `confirm_action` and `drop_action` take no id (`ApprovalGate._presented`). Every send and delete stages (the `_stage` call in each app tool). `--` follows every osascript script, and model text travels as argv alone (`OsaRunner.jxa` and `applescript`). An attachment passes the task's read rules (`MailTools._attachment`). A staged action expires on the gate's clock (`ApprovalGate.run` and `_drop_expired`). The look, the typing and the copy run only for a screen task the owner started in the open conversation, while his latest words there are his own and recent (`TaskPresence.absence`). The text goes to the clipboard for a terminal, a code editor's terminal panel, a password field, Jarvis's own terminal and an unknown app (`TextTyper._refusal`). One write runs at a time, and a call cancelled before the write leaves the field as it is (`TextTyper._gated`). A learned skill line rests on the owner's quoted words in one task, or on `min_tasks` (3) tasks (`SkillVerify._valid` plus the one `RULE` verifier query). Every field reaches a prompt through one escaping renderer (`prompt_value.quoted`). The owner's own `SKILL.md` stays whole: retire and restore move the folder, and a revision keeps every front matter key and copies the old file to `history/` (`WorkerTypeStore.retire`, `restore` and `revise`). Types stay inside `data/worker_types` (`SLUG.fullmatch` in the store). An unrecoverable error raises where it happens; handling stays where a real recovery exists: an app that is closed, a permission the owner grants, a timeout worth checking once, a refusal the worker can act on, and a model reply worth reading again tomorrow.

**Alternatives considered:**
1. A layer per edge case, with its own catch and its own test.

**Reason:** Each invariant holds through one part with one test, so the cost of changing it stays inside one file.

**Status:** decided by the owner (2026-11-15, "start deleting stuff").

## D-436 Voice Processing I/O cancels echo on one audio engine

**Date:** 2026-11-15

**Decision:** How echo cancellation runs, and the fallback path.

**Chosen option:** `VoiceProcessingEngine` (`audio/voice_processing_engine.py`) runs one
`AVAudioEngine` with voice processing enabled on its input node. `TapInputStream` delivers capture
resampled to 16 kHz, and `PlayerOutputStream` fills a player node feeding the main mixer at 24 kHz
mono. Both carry the sounddevice stream interface that `MicStream` and `AudioPlayer` consume.
`VoiceBuilder.build` starts the engine in voice mode with `audio.echo_cancel` on and both devices
unset. While a lane plays, `HalfDuplex` calls `SpeechInput.set_echo_listening(True)`, which routes
blocks to `MutedNameSearch` with the comma rule lifted, so the owner's name alone cuts the reply
and `TurnController` opens his utterance from the name's sentence. A chosen device or a failed
start logs one line, sets `audio.echo_cancel` false and leaves the half-duplex gate in force.

Measured on this machine (2026-11-15, M1 Pro, macOS 26.6.2, Python 3.13.5, pyobjc-core 13.0):
`objc.loadBundle` loads AVFAudio with pyobjc-core alone and exposes `AVAudioEngine`,
`AVAudioPlayerNode`, `AVAudioFormat`, `AVAudioPCMBuffer` and
`AVAudioInputNode.setVoiceProcessingEnabled_error_`; `AVAudioPCMBuffer.floatChannelData()` reaches
numpy through one ctypes cast; registered block metadata lets the tap and schedule calls take
Python callables; `soxr.ResampleStream` resamples 48 kHz to 16 kHz; a process that creates an
engine under the agent sandbox ended with exit 137 at teardown, while formats and buffers alone
exit cleanly. Estimates from general knowledge: voice processing costs 3 to 5 percent of one
core, `soxr` resampling stays under 1 percent, and the Python callbacks match the PortAudio
callbacks in rate and cost; Parakeet streams during Jarvis's speech only while the VAD of the
name search hears speech, at the cost of the muted name search.

**Alternatives considered:**
1. Half-duplex muting, with playback dropped from the microphone.
2. The `voice_barge_in` detector, which waits for 500 ms of speech and two words.
3. An external canceller at the `SpeechInput` block gate.

**Reason:** One engine carries the samples Jarvis plays and the samples it hears, so the system
canceller removes the echo before the name search reads it.

**Status:** decided by the owner (echo cancellation on by default; while Jarvis speaks, the name
alone interrupts).

---

## D-437 Sends and deletes keep the gate's read-back as their one question

**Date:** 2026-11-15

**Decision:** How an advance "send it" relates to the gate's read-back for sends and deletes.

**Chosen option:** The read-back stays, as the single question of a send. The gate binds the
owner's yes to the exact action it put to him, and an advance "send it" approves content outside
the read-back. The owner's test carries the risk: the work can stage a second send
outside his words, and an advance "send it" covers whichever action reached the gate
first. A Mail compose window shows a draft while the staged send is a separate object whose
account, recipients and body can differ. Decision 11 allows an advance yes where it can be made
safe, and that needs the gate's own read-back. System 1 asks the read-back as its single question
("… Send it?"), the owner's "send it" after the read-back approves, System 1 confirms silently, and
the outcome is one short line.

**Alternatives considered:**
1. An advance "send it" approves whichever action reaches the gate first.
2. The read-back as the single question, with System 1 silent after the owner's yes.

**Reason:** The read-back is the gate's own identification of the action it staged, so the owner's
yes binds to the account, recipients and body he was shown.

**Status:** decided by the orchestrator.

## D-438 System 1 starts work for every app action outside its quick set

**Date:** 2026-11-15

**Decision:** Which route System 1 takes for app actions outside its quick set.

**Chosen option:** System 1 starts work for every act outside its quick set, and the quick set
stays as it is. Edits and deletes need a lookup first (the event or reminder id), deletes need the
gate's staging, and both live in the workers' tool sets with that staging. The long tail (mail
search, flags and moves, lists, calendars, Chrome) needs the same route, so the instinct to start
work exists regardless and one route is the fewest parts. Growing the quick set adds large schemas
to every System 1 turn, slowing Haiku and widening its context for acts the owner makes a few
times a day; the extra hop costs seconds on acts whose delete waits for a read-back anyway. The
frame now carries the route, and the new prompt states it.

**Alternatives considered:**
1. Grow the quick set to cover edits, deletes and the long tail.
2. System 1 starts work for acts outside its quick set, with the quick set as it stands.

**Reason:** One route carries the long tail as well, so the instinct to start work lives in one
place at the fewest parts; large tool schemas cost every System 1 turn, and the extra hop costs
seconds on acts that wait for a read-back.

**Status:** decided by the orchestrator.

## D-439 Hands reach the Mac by one route each, for every app and every screen

**Date:** 2026-11-15

**Decision:** How `type_text` reaches the front app's field, how echo cancellation starts, how
the Qwen model folder is chosen, and what size a page or picture panel takes.

**Chosen option:** Typing writes through Accessibility into the focused field of the app in
front. A successful set with a readable value before and the text inside the value after types
the text; every other outcome pastes the text with Command-V into the same app. The route holds
for every app, terminals and password fields included (Denis, 2026-11-15). Voice processing
starts after the engine's output node and main mixer exist, with the out-parameter metadata
registered on `startAndReturnError:` and `setVoiceProcessingEnabled:error:` so both calls return
`(ok, error)`; a failed start reports the error's domain and code and leaves Jarvis on the
half-duplex path. `tts.qwen_size` selects the Qwen model folder, `small` the 0.6B model and
`large` the 1.7B model. A page or picture panel takes the size of its content within the visible
frame, keeping its top-right corner and the minimum width and height.

**Alternatives considered:**
1. Per-app typing rules, with the clipboard holding the text for the owner's Command-V.
2. Voice processing enabled on the input node before the output graph exists.
3. One config key per Qwen model folder, and a fixed panel frame.

**Reason:** Each route follows what the Mac answers: the field's own value confirms the write,
the engine's output graph carries voice processing, one setting names the model, and the
content's size is the panel's size.

**Status:** decided by the owner (the typing route and the Qwen setting) and the orchestrator
(the voice-processing order and the panel fit).

---

## D-440 Worker lifetimes: temporary and persistent companions

**Date:** 2026-11-15

**Decision:** How a task's lifetime is chosen, what a companion keeps between the owner's
messages, how it ends, and how the next round answers faster.

**Chosen option:** Lifetime is one field on the task, `persistent`, set by System 1 on the
owner's own turn: a temporary task answers and ends; a persistent task is a companion that
answers, then waits, keeping its session open, its memory rolling and its place across a reload
until System 1 ends it with `cancel_task`, it rests quiet for `workers.persistent_idle_s`
(1800 s), or the full shutdown takes it. A task with `screen` is persistent. A companion's round
ends in status `waiting` and delivers its answer as a `done` round does; the task reaches `done`
through an end. Every end is quiet: the event carries `quiet=True` with empty speech, detail,
sources, evidence and places, and System 1's context lists the task among finished tasks. A
started companion appears in System 1's context as
`<id> | with you, <status> | <duration> old | <model> | <question>`.

A companion's session rolls like System 1's and System 2's: `RollingHandover` with
`carry_verbatim` 128000, `handover_at` 500000, `force_at` 800000 and `context_window` 1000000,
mirrored from D-039. The live session serves every round while the next one is built. A reload
carries every living companion with its rolling state and warms it on adopt; the full shutdown
ends every companion. A companion started with model `opus` runs on `workers.persistent_model`
(sonnet). Its session takes `workers.persistent_budget_usd` ($40): a Haiku session to 500k
tokens costs about $2-3 at D-039's measured $0.023 per warm reply at 454k, and a Sonnet one an
estimated $15, unmeasured. The CLI's `max_budget_usd` counting one connected process across its
queries (A7) stands unverified; each handover opens a new process and a new cap.

The speed choice (section 6.7 of the round 9 plan): a warm companion from the first request
stays connected through 30 minutes of quiet and a reload, which saves the reopen (1-3 s) and
the cold first call (3-13 s) on every follow-up more than 300 s after the last, within the
prompt cache's lifetime; `WorkerAnswer` accepts speech alone and a companion's brief asks for
it, saving about 300-600 output tokens per round, roughly 1.5-4 s at 150-200 tokens per second
(rates from general knowledge, unmeasured), and the relay is one line. Direct routing of the
owner's words to a living companion waits in `docs/BACKLOG.md`: it saves System 1's time to the
tool call (about 1-2 s) and costs a second actor on the same words, since System 1 also messages
the companion and the companion then acts twice; a classifier that decides the target is the
open work, and decision 7 makes routing understanding. The warm companion and the short replies
carry the larger share of the gain.

**Alternatives considered:**
1. A companion closed between rounds like a temporary task and reopened on the next message.
2. The CLI's auto-compaction for companion sessions, which runs inside the live query.
3. Direct routing of the owner's words in parallel with System 1 (the backlog item).

**Reason:** The work sets the lifetime: work that stays with the owner keeps its session, its
memory and its place, and a one-off task answers and ends.

**Status:** decided by Denis (companions that stay, and the speed of decision 12) and the
orchestrator (the field, the rolling numbers, the guards and the speed choice).

---

## D-441 Tool narration shaped by the prompt

**Date:** 2026-11-15

**Decision:** What the owner hears across a System 1 turn that calls tools, and where the
behaviour lives.

**Chosen option:** Every sentence System 1 writes is spoken as it completes. The sentence before
a tool call is the acknowledgement; once it states the act, System 1 ends the turn with
`<|nothing|>` after the tool, and speaks again only for something the owner cannot see or must
decide. A worker round that ends `done` or `waiting` with empty speech ends its turn in silence.
Each tool result logs `Tool answered in {:.2f} s`.

**Alternatives considered:**
1. A rule in `stream()` that holds or drops sentences written around tool calls.

**Reason:** Model output reaches speech whole; code is the guardrail and the prompt shapes what
the model says.

**Status:** decided by Denis.

---

## D-442 System 1 on Sonnet, each spoken line sent once, open workers shown open

**Date:** 2026-11-16

**Decision:** System 1's model and thinking mode, which `[Said aloud]` lines a turn carries
(backlog M3), and how a finished worker with an open session reads in the `[Task]` lines.

**Chosen option:** `claude.roles.responder` is `sonnet` at medium effort with
`responder.thinking: disabled` (first-token median 1.62 s, research/notes/r10_latency.md).
`SessionPrompt` records `opened_ts` and the `said` turn ids; `ContextAssembler.for_turn` sends
the `[Said aloud]` line of each earlier assistant turn that started after `opened_ts` and stays
outside `said`, and `Responder` adds the sent ids to `said`. A new session holds the earlier
lines through its summary, carried lines and catch-up lines. `TaskPort.open_finished` returns
the done tasks whose session stays open; each reads
`<id> | open, ready for follow-ups | answered <ago> | <question>` among the live `[Task]` lines
and leaves the finished lines.

**Reason:** The turn context grows by one line per reply, and follow-ups reach the worker that
holds the work.

**Status:** decided by the orchestrator (Sonnet, M3) and Denis (open workers).

**Correction (2026-11-22):** `responder.thinking` is `adaptive` with a brief-thinking prompt line (commit bcc38e4, 2026-11-16); research/notes/r10_latency.md Run 2 measured that `disabled` leaves thinking at the adaptive level.

## D-443 Voice galleries keep their central embeddings; corrections cover every turn of a label

**Date:** 2026-11-16

**Decision:** Which embedding a full voice profile replaces, and how many turns one
`correct_speaker` call covers.

**Chosen option:** A full profile replaces the embedding farthest from its centroid, the MDIST
template-update rule of Uludag, Ross and Jain (2004). `correct_speaker` takes `this`,
`previous` or `every_turn_of` with `heard_as`, the label those turns carried; every matched user
turn of the conversation records its segments as corrections in one call, and one
`SpeakerCorrected` event carries the turn ids, the person id and the person's display. The
nightly band fit stays as it is (research/notes/r10_identity_study.md).

**Reason:** The owner's profile held ten embeddings with a mean pairwise cosine of 0.08 after
1,255 updates, and his median own score fell from 0.86 to 0.55 in six days; a profile of central
embeddings follows the dense core of a voice. Denis corrects runs of turns in one sentence.

**Status:** decided by the orchestrator's study agent (Moth).

## D-444 A request belongs to the speaker of its long runs

**Date:** 2026-11-18

**Decision:** Which voice owns a voice turn for `OwnerTurn`, the one boundary for the owner's
tools, writes and owner-only actions.

**Chosen option:** Each `HeardRun` carries `speech_s`, the summed length of its labelled
segments. `OwnerTurn` judges a voice turn by its runs of at least `people.short_run_s` (1.5 s)
of speech, the speakers of the request, and by all its runs when none is that long; the turn is the
owner's own when every judged run is the owner's at band `known`; a `tentative` band labels the speaker and the tools need `known`. A
typed turn stays the owner's. `OwnerTurn.refusal` names the run that keeps a turn from the owner, and `start_task`
logs `Task <id> starts without the owner's tools: <reason>` for a System 1 task.

**Reason:** Two of Denis's requests started tasks without panel, Mac,
screen and browser tools: a 0.44 s "Jarvis" labelled Guest 4 and a 0.34 s "Hey Jarvis, so"
labelled Guest 3 shared the utterance with his known runs of 3.69 s and more
(research/notes/r14_voice_labels.md). Speaker embeddings of short segments are unreliable, so
the long runs carry the identity of the request; a guest who asks speaks a long run of his own.

**Consequences:** A short phrase from another voice inside the owner's long request, about a
second of speech, rides with the owner's request.

**Status:** decided by the orchestrator (Gatekeeper).

## D-445 Speech during a reply waits for the next reply; direct address cuts

**Context:** Denis asks Jarvis a question and, while Jarvis thinks, speaks to someone else
in the room. The reply stopped at that speech and Denis lost his
answer (research/notes/r14_queue_reply.md).

**Chosen option:** Speech that arrives while a reply runs is held in `QueuedSpeech`, in arrival
order, with no cap; the next reply writes every held utterance and typed line as its own user
turn, oldest first, and System 1 answers them all in one `mind()` query whose speakers are the
runs of every held item, joined by `SpeakerRuns.join`. An idle tick replies to held speech alone;
a commit or typed line carries it ahead of its own turn. Speech that addresses Jarvis by the wake
rule of `NameGate` cuts the reply from the name's sentence. Speech inside the resume window
continues the owner's turn and cuts, as before. Held spoken turns carry no end-of-turn mode,
since the `turns` CHECK holds the existing modes.

1. The comma rule applies during playback too: echo listening wakes by the same rule as the
   muted gate, because Denis asked that only direct address interrupts.
2. Typed lines follow the addressing rule: "Jarvis, …" or an empty line cuts, and every other
   typed line queues.
3. Additions after the resume window queue; "Jarvis, actually…" redirects.
4. Speech during playback without the name stays unheard.
5. A cut while System 1 thinks, before any word plays, writes no assistant turn and adds no
   note; System 1 reads the request and then the addressing line. The interruption note covers a
   cut during speech: what was heard and what stayed unsaid.
6. The name addresses Jarvis when a comma follows it, or when a sentence mark follows it and a
   comma or sentence mark precedes it. "Jarvis, stop.", "Okay, Jarvis, look", "Thanks,
   Jarvis.", "So, Jarvis?" and "Jarvis." address him; "by the way, Jarvis is going to look at
   that now", "I told Jarvis." and "you know how cool Jarvis is" mention him. One rule serves
   waking, cutting and typed lines.
7. Each held turn keeps its own speaker; the owner checks judge only the request turn's own
   runs, and the mind reads the held runs as context. A key stop and an idle tick while muted
   write the held turns with no reply. A write that fails returns the items to the hold.
8. A name cut after the resume window writes the commit as standing, the end of the owner's
   turn.

**Measurement:** of 18 logged name cuts during playback (data/logs/jarvis.log, 2026-11-08 to
2026-11-18), 16 carried vocative punctuation and pass the rule; the other 2 named Jarvis inside a
sentence, which now queue.

**Decided by:** Denis, 2026-11-18.

## D-446 Speech during a reply queues, and the prompt carries no open-question rule

**Context:** Speech that arrives while System 1 is thinking or speaking queues on the running
reply and reaches System 1 together after it; only speech that addresses Jarvis cuts the reply
(D-445 records the queue mechanism).

**Chosen option:** `config/prompts/responder.md` carries no rule about keeping the owner's
question open while others speak. The queue delivers the owner's answer before System 1 hears the
room talk. The interruption note stays: a cut during speech tells System 1 which part of its
generated reply the owner heard and which part stayed unsaid. A cut during thinking adds nothing:
System 1's history shows the request and then the addressing line.

**Decided by:** Denis, 2026-11-18.

## D-447 Workers carry the owner's skills as a skills-only plugin

**Context:** The owner writes skills for working with Claude. Jarvis's workers carry them, so they
work the way he works, while permissions, folders and gates stay Jarvis's.

**Chosen option:** `workers.plugin_dir` (default null) names the owner's Claude Code plugin root,
which must hold a `skills` folder; null means the workers' skill list is empty and no plugin
loads. The root is the repository's `plugins/` folder (gitignored), which the owner fills
himself: a `skills` symlink to his skills folder and any other plugin parts he wants, with
`.claude-plugin/plugin.json` optional. Jarvis writes nothing into it. Every worker
session (first start, companion, relaunch) loads it through the `plugins` option and holds the
`Skill` tool in `tools` and `allowed_tools`, in `safe` and `auto` mode. System 1, System 2 and
every internal pass run with their own tool lists. The plugin carries what the owner puts in it,
and `setting_sources`, the permission mode, the deny rules and `FolderPolicyHook` are Jarvis's.
`plugin_dir` lies outside `paths.data_dir`, so every symlink under `data/` stays inside it.

System 1's prompt carries `## My skills`, one line per skill with its description. `start_task`
takes `skills`, a list of names from that section (the skills of `<plugin_dir>/skills`); `OwnerSkills.admit` keeps the known names and
the reply names the unknown ones. The chosen names persist on the task as `worker_tasks.skills`
(schema version 17, JSON list), and the worker's system prompt carries `## Your skills`, the
folder of the skills, followed by one `## Your skill: <name>` block with the skill's text per
chosen name, after the worker type's section. The worker prompt names the real skills folder,
which lies inside the read root.

Skill texts of worker types carry any length: `worker_types.max_skill_chars`, the truncation in
`WorkerTypeStore` and the length check of the skill pass leave the code. The other draft checks
stay, and every worker type keeps a non-empty skill text.

**Decided by:** Denis, 2026-11-18.

r15 ANE measurement (agent Fluid, 2026-11-19): downloaded FluidInference/parakeet-tdt-0.6b-v3-coreml at 7dd20fe6 (Preprocessor, Encoder, Decoder, JointDecisionv3; 475 MB) and built FluidAudio v0.18.3 (c8b41f98) with its NemoTextProcessing v0.3.1 artifact (checksum verified) in the session scratchpad /private/tmp/session/scratchpad/ane/; coremltools 9.0 ran ephemerally through uv run --with; the repository and pyproject.toml stay unchanged; results in research/notes/r15_ane_parakeet.md.

## D-448 System 1 starts at every pause; end-of-turn prediction leaves the turn path

**Date:** 2026-11-19

**Decision:** How Jarvis decides when to reply to speech.

**Chosen option:** Speech is transcribed sentence by sentence. After `turns.start_silence_s`
(0.4 s) of silence the tracker reads the transcript so far and starts System 1's reply on it; the
turn commits on that transcript once the reply is ready with words or a held tool call, and
Claude's own first-token time is the pause before Jarvis speaks. A reply of `<|nothing|>` keeps
the utterance open: the same speaker's next words continue it, and silence reaching
`turns.silent_close_s` (8 s) records it with no reply. A responder prompt line asks for
`<|nothing|>` while a thought is clearly unfinished. Speech before a words commit's first audio
resumes the turn; a commit on a held tool call or on `<|nothing|>` has begun its answer, and
speech after it follows D-445. Smart Turn, the end-of-turn judge, policy, features, calibration,
replay and pause audio leave the code; the fusion and face modules stay with the vision code. The
pause log keeps one record per pause under rule version `start-1`. Pocket TTS clauses start 20 ms
before their first sample above -45 dBFS.

**Basis:** research/notes/r15_voice_latency.md and r15_turn_taking_advice.md; Wave 0 measured a
6 ms interrupt-to-drained time on one warm session, so one session carries the started replies.

**Status:** decided by Denis

## D-449 WhatsApp runs through the Accessibility API; sends and calls are staged

**Date:** 2026-11-20

**Decision:** How the workers reach the WhatsApp desktop app.

**Chosen option:** `WhatsAppApp` drives the app's window with pyobjc (`ApplicationServices`
Accessibility, `AppKit`, Quartz key and scroll events) and pastes text through the `Clipboard`.
`WhatsAppTools` serves `whatsapp_chats`, `whatsapp_open`, `whatsapp_scroll`, `whatsapp_send`,
`whatsapp_send_file` and `whatsapp_call` behind `automation.whatsapp` (off by default).
Navigation runs at once; a message, a file and a call stage through the approval gate with a
read-back and run after the owner's yes. Chat rows are read by name; previews and message search
results stay unread.

**Basis:** live measurement of WhatsApp's accessibility tree on this machine.

**Status:** decided by the orchestrator


## D-450 One concept, skills; one `start_task` for both selves

**Date:** 2026-11-20

**Decision:** How skills, tasks and the two selves relate.

**Chosen option:** "Skills" is the one concept. Learned skills live in `data/skills`; the owner's
come from `skills.owner_plugin_dir`. `start_task` is one tool for System 1 and System 2, and each
self acts on the tasks it can list. A task records the skill slugs it started with in `skills`;
a skill's recency is the latest start of a task that names it, so a used skill stays active. The
skill pass reads the owner's skill names and descriptions as read-only context and learns what
they leave uncovered. System 2's prompt shows the `## My skills` menu.

**Basis:** plans/PLAN_R16_SKILLS.md.

**Status:** decided by the orchestrator


## D-451 The session bridge reaches the owner's Claude Code sessions

**Date:** 2026-11-20

**Decision:** How Jarvis sees and talks to the Claude Code sessions the owner runs himself.

**Chosen option:** `Sessions` (`src/jarvis/sessions/`) reads Claude Code's session registry and
transcripts and writes to a session's socket. It runs when `sessions.enabled` is true, and both
selves hold `list_sessions`, `message_session` and `interrupt_session`. `SessionWatcher` publishes
`SessionFinished` when a session turns from busy to idle; the turn controller proposes it as one
`[Session <name>]` line (source `session`, priority 2, 30 minute expiry) and the reflection loop
logs the same line. `SessionBridgeFault` arrives as one `[Status]` line that says the session
bridge needs an update.

**Basis:** plans/PLAN_R17_SESSIONS.md.

**Status:** decided by the orchestrator


## D-452 Wake mode: general and strict

**Date:** 2026-11-22

**Decision:** How strictly punctuation around the owner's name must address it before the name
wakes Jarvis.

**Chosen option:** `listen.wake` is `general` or `strict`, and `NameGate` applies it on every path
that judges the name (waking from mute, echo listening during playback, the backchannel guard and
typed lines). `general` accepts a comma after the name, or a sentence mark after it with a comma or
sentence mark before it. `strict` accepts a comma after the name. The shipped value is `general`.

**Reason:** the owner tries a stricter address rule in daily use.

**Status:** decided by the owner


## D-453 Jarvis's sessions carry the entrypoint sdk-py-jarvis

**Date:** 2026-11-22

**Decision:** How Jarvis tells its own Claude sessions from the owner's in the Claude Code session
registry.

**Chosen option:** `ClientFactory` sets `CLAUDE_CODE_ENTRYPOINT=sdk-py-jarvis` in the env of every
role. `SessionRegistry.list` keeps the entries of kind `interactive` or `bg` whose entrypoint
starts with something other than `sdk-`, so the owner's terminal and editor sessions are listed.

**Reason:** Jarvis reaches every session of the owner's and none launched through the Agent SDK,
its own and other Jarvis builds included.

**Status:** decided by the orchestrator

**Step E0 output** (`uv run python plans/r11_entrypoint_check.py`, a client opened with
`CLAUDE_CODE_ENTRYPOINT=sdk-py-jarvis`): the reply was `OK` and the registry listed
`cli interactive` (two entries), `sdk-py interactive` (one entry), `sdk-py-jarvis interactive`
(one entry, the check's own session) and `cli bg` (one entry).


## D-454 Speaker labels follow sentences

**Date:** 2026-11-22

**Decision:** The unit of a speaker label inside a speech segment.

**Chosen option:** `SegmentSplitter` cuts a segment at each sentence end of its utterance's words
(the midpoint between a word ending in `.`, `?` or `!` and the next word), and a run under
`people.short_run_s` (1.5 s) joins its previous run, or its next run when it is the first.
`SpeakerLabeller` keeps the latest words of each open utterance for the cut. A run under
`short_run_s` that starts within `stale_track_s` after Jarvis's latest turn labels as the person
that turn addressed when its score reaches that person's assignment threshold. The window
clustering and its eight `people.split_*` settings leave.

**Reason:** D-130's window clustering made 38 false splits and missed 68 changes on the synthetic
set, and D-444 records 0.44 s and 0.34 s fragments of the owner's request labelled as guests. A
sentence carries enough voice for a match, and the owner's vision is that people take turns, one
sentence one speaker. This revises D-130's splitting and keeps its gallery anchor.

**Status:** decided by the orchestrator


## D-455 The yes has a general and a strict mode

**Date:** 2026-11-22

**Decision:** How the approval gate hears the owner's yes.

**Chosen option:** `automation.confirm`. `general`, the default: a turn since the read-back
approves when every run is the owner's at band `tentative` or `known` and the latest user turn
that started before the read-back is the owner's own and ended within `automation.approval_s`
seconds before the read-back. `strict`: a typed turn or one his voice speaks at band `known`. In
both modes the confirming turn is the latest user turn since the read-back; when it fails the
mode's owner test the action waits, and earlier turns approve nothing. `OwnerTurn`'s rule for tools and writes (D-444) stays.

**Reason:** the owner's short yes after a read-back labels as him at band `tentative` and waits
(log 2026-11-21 08:42:44). Gallery learning from low-confidence clips stays with the live
`correct_speaker` tool, which moves a clip when the owner corrects it in that turn or the next;
the sleep pass's corrections carry no clip. The typed "yes" is the terminal fallback.

**Status:** decided by the owner


## D-456 The rare tiers catch up at the next start

**Date:** 2026-11-22

**Decision:** when the daily and weekly maintenance tiers run for an owner who quits before
their slot.

**Chosen option:** The daily and weekly tiers whose slot passed while Jarvis was stopped run in
the background at the next start. Shutdown runs the end-of-conversation drain
(`MaintenanceRunner.drain_end`) and stops. The daily and weekly tiers record each finished job
by its stable name (the key in the tier's dict where `MaintenanceBuilder` lists the jobs) within
their slot, so a tier cut by a restart or a reload runs only its missing jobs at the next start.
The daily pass covers the day before its slot's date.

**Reason:** the catch-up at start covers a missed slot, and a wait at shutdown is unwanted
(Denis, 2026-11-22). This replaces the earlier choice of `MaintenanceRunner.at_shutdown` with
`sleep.shutdown_ahead_h` and `sleep.shutdown_cap_s`, which leave.

**Status:** decided by the owner

## D-457 Items reach System 1 once and wait for the room

**Date:** 2026-11-22

**Decision:** how worker results, session notices, intentions, status lines and second thoughts
reach System 1 while the owner speaks, and what a speech start does to an interjection that has
yet to play.

**Chosen option:** every line System 1 is told enters its session once. A worker, intention,
question, status or session proposal is accepted the moment the turn state is `idle`
(`ProposalGate`); the heartbeat keeps its 3 s lull, its presence, quiet-hours, busy and cooldown
rules, since it is Jarvis's own initiative. A worker, intention, status or session proposal that
waits while the owner speaks or pauses, and a second thought that arrives then, rides with his
next query through `turns/riders.py` (`Riders`), its lines first, and leaves the queue as
delivered once that query reached the session; a query that failed before it reached the session
returns them. A withdrawn early reply whose query reached the session counts its thoughts and
riders as delivered and its next query opens with `UNHEARD`. A speech start while an interjection
runs, before its first audio, holds it: the controller cuts the interjection, starts the owner's
utterance at the onset, marks the proposal delivered, and `Responder.held` opens the next query
with a `[Context]` line that the reply stayed unheard; an interjection held before its query
reached the session returns its proposal to the queue. A cut second-thought repair whose query
reached the session resolves `absorbed`. Approval questions and heartbeat items wait for the gate
alone (D-388). The responder prompt tells System 1 to answer the person first and add the news in
a few words, and to raise an unheard reply at the next natural moment.

**Reason:** the owner, 2026-11-22: a line sent into System 1's session stays there, so an item
is sent once; the 1 s idle timer only shifted the moment Jarvis spoke; a person speaking holds
Jarvis's sound, never its knowledge. This revises the gate's 1 s idle for items
(`WORKER_IDLE_S`, recorded only in the gate's docstring), the return of a streamed withdrawn
reply's thoughts in D-448, and the cut interjection that stayed out of the delivery ledger.

**Status:** decided by the owner

## D-458 The submitted turn shows when System 1 starts on it

**Date:** 2026-11-22

**Decision:** when the owner's submitted turn appears on screen, and what the pause metric times.

**Chosen option:** `UtteranceTracker` publishes `TurnProvisional` with the utterance's words when
the early reply starts at the pause, and `TurnWithdrawn` when a speech start withdraws that reply
or the utterance closes unanswered. The screen shows the turn from `TurnProvisional`. The log line
"Reply audio X s after the owner stopped speaking" times from the VAD stop of the committed
pause, the end of the owner's last words, to the first playing tick; the time before an early
reply that the owner's own continuation withdrew belongs to his speaking time.

**Reason:** the owner, 2026-11-22: the turn is on screen the moment System 1 starts on it, and
the wait he experiences runs from his last word. This revises the screen side of D-448 and the
timing origin of the pause metric (the commit time).

**Status:** decided by the owner

## D-459 Session messages follow the owner's words

**Date:** 2026-11-22

**Decision:** when a message or interrupt reaches one of the owner's Claude Code sessions, and
which self holds the send tools.

**Chosen option:** `message_session` and `interrupt_session` send at once when the turn System 1
answers is the owner's own (`OwnerTurn.holds` on `Responder.answering`, which names the owner
turn the running query answers when every line of the query comes from his turn; a query that
carries riders (results, notices, thoughts) or a steer, and an injection query, answer None).
Any other message
waits, one per session: System 1 reads it back, and a later call within `automation.approval_s`
sends it once `OwnerTurn.confirmation` finds the owner's yes, the same rule that confirms staged
sends and deletes (D-455). System 1 holds the read and send tools; System 2 holds
`list_sessions`, `read_session` and `watch_session`. A message sent at once clears the
session's waiting message.

**Reason:** a message can carry instructions to a session running in bypass mode, so text that
started outside the owner's words waits for his yes. This revises D-451's tools for both selves:
System 2 sees the sessions, and acting on them is System 1's. System 2 observes and corrects;
every outward action belongs to System 1, where the owner's turn and his yes decide.

**Status:** decided by the owner

## D-460 jarvis init writes the Jarvis section once

**Date:** 2026-11-22

**Decision:** how the owner's Claude Code sessions learn that a message from Jarvis is his.

**Chosen option:** `uv run jarvis init` appends a `## Messages from Jarvis` section to
`~/.claude/CLAUDE.md` (`--claude-md PATH` names another file) when no heading of that name is
present. A heading counts when its text starts with `Messages from Jarvis`, at any level and in
any case. A file `init` cannot read or write gets one line naming the path and the reason and
exit status 1. Each message Jarvis sends opens with `Message from Jarvis, for <owner>:`, the
header the section names. Later first-install steps join `init`.

**Reason:** the owner's sessions treat a message from Jarvis as his words; init stays idempotent;
a signed-message hook on `UserPromptSubmit`, proven to fire for cross-session messages in
`research/notes/r11_sessions.md`, is a later step.

**Status:** decided by the owner

## D-461 The owner's skills are the one source of skills

**Date:** 2026-11-22

**Decision:** Jarvis stops writing and reading its own learned skills and the worker types; the
skill pass, its role, budget, job, tools and migration leave.

**Reason:** Denis: workers are Claude Code sessions that reach memory and his own skills; his
skills evolve where every Claude Code session uses them; Jarvis edits one of them through a
worker when he asks.

**Status:** decided by the owner

Supersedes the learned-skill half of D-363 to D-370, D-380, D-404 and D-450.

## D-462 Two AEC3 wheels in the `echo` dependency group

**Date:** 2026-11-22

**Decision:** `uv add --group echo pywebrtc-audio livekit` installs `pywebrtc-audio` 0.2.0 and
`livekit` 1.3.0 (with `aiofiles` 25.1.0 and `types-protobuf` 7.35.1.20261122) into the project
`.venv`. Production dependencies stay as they are, and `uv sync --group echo` installs the group.
`uv run python -m tools.echo_check` runs both wheels over the same recordings. The measurement is
a developer tool that sets the canceller's shipped defaults, run once by the owner; every
installation adapts to its room by itself.

**Reason:** Both wheels carry WebRTC AEC3 under Apache-2.0 for 16 kHz mono frames of 10 ms.
Maturity favours `livekit`; size and a direct API favour `pywebrtc-audio`. Residual echo and
double-talk in Denis's room decide the production choice, so the measurement runs both.

**Status:** decided by the orchestrator, pending the numbers of `tools.echo_check`

## D-463 Jarvis removes its own echo with AEC3 on a plain microphone

**Date:** 2026-11-22

**Decision:** how Jarvis keeps its own voice out of what the microphone hears while it speaks.

**Chosen option:** a plain microphone on any input and output device; `AudioPlayer` writes every block it plays, with the time it reaches the speaker, to a `PlaybackReference`, and `EchoCancelledInput` runs each 10 ms microphone frame against it through one livekit AEC3 (`EchoCanceller`: echo cancellation, noise suppression, high-pass filter, delay estimated by AEC3) that lives for the run. The cleaned signal feeds everything that reads the microphone, and during playback the name search, so the name alone interrupts (D-436's rule). `audio.self_duck_db` (default 0) sets `SelfDuck`, which lowers only Jarvis's own playback while someone speaks over it. A short reply that starts up to 1 s before the end of Jarvis's turn gets the addressee rule of the speaker labeller. macOS voice processing, its ducking, gain control and tap watchdog leave the app, and the echo tool records the plain microphone only.

**Reason:** the owner's reasons: macOS voice processing ducks other apps, with no zero level, and a canceller that holds Jarvis's exact samples lets a normal voice interrupt. On the owner's recording at his normal volume (research/notes/r11_echo.md, data/echo_check/20261122-170105/), a warmed livekit AEC3 removes 40 to 63 dB of Jarvis's voice, its residual peaks 11.2 dB over the room floor (under the 13 dB foreground margin), triggers the voice detector zero times in 9.8 s and reaches no person's tentative floor (highest 0.22), and his "Jarvis, what time is it?" spoken over playback comes through with the name and owner cosine 0.48. livekit removes about 10 dB more than pywebrtc-audio on the same audio. `self_duck_db` stays 0 by the owner's choice to keep Jarvis's voice level while the canceller alone carries the case; a 6 dB duck restored the name on the hardest synthetic overlap. This supersedes D-436's engine and D-020's deferral and keeps D-436's rule that the name alone interrupts during playback.

**Status:** decided by the owner.

## D-464 The live test of the echo canceller

**Date:** 2026-11-22

**Decision:** what the first live test of the AEC3 capture path adds to the log and keeps unchanged.

**Chosen option:** `JarvisTools` logs one INFO line per tool call, `Tool <name> returned: <text>`, with the first 300 characters of the result, and the responder prompt asks System 1 to use the words a tool's result gave when it tells what the tool did. `EchoCancelledInput` logs its stamp re-anchors at INFO and, through `EchoSpans`, one INFO line per playback span (one span per reply, ended after 1.5 s of all-zero reference reads or when the stream stops), `Echo over playback <s> s: microphone <dBFS>, cleaned <dBFS>, removed <dB>, re-anchors <n>`; with `audio.echo_dump` true (default false) `EchoDump` saves each span's microphone, reference and cleaned audio as three 16 kHz WAV files under `data/echo_dumps/<YYYYMMDD-HHMMSS>/`, newest 20 folders kept, the audio callback handing the span's block lists to the dump and its daemon thread joining and writing them. After a withdrawal the live line shows the partial's words that start at or after the end time of the withdrawn entry's last word. `NameGate` logs the wake-word line at INFO for the streaming and batch passes. The canceller settings are AEC and high-pass on, noise suppression and gain control off.

**Reason:** the option sweep on the normal-volume session (research/notes/r11_echo.md, "Canceller options on the normal-volume session") finds the name in the recorded double talk with every option set, noise suppression lowers the residual by 11 dB, and the owner's clean voice scores 0.73 through the canceller against 0.70 on the raw microphone.

**Status:** decided by the orchestrator

## D-465 Echo aligned by one duplex stream; tool failures reach the log; short runs take their neighbour's voice

**Date:** 2026-11-22

**Decision:** how Jarvis lines up its own voice with the microphone, how a failing tool reaches System 1, and which speaker the shortest runs take.

**Chosen option:** With `audio.echo_cancel` on, `DuplexAudio` runs the speaker and the microphone on one 24 kHz `sounddevice` duplex stream on `(audio.input_device, tts.output_device)`. Each callback plays the player's block, resamples that block and the microphone block to 16 kHz with two identical `soxr` streams, and runs the one `EchoCanceller` on whole 10 ms frames, so the far end of every frame is the block the speaker played in the same callback; cleaned blocks reach `MicStream` with wall-clock stamps from the callback's `inputBufferAdcTime`. A stream that cannot open falls back to separate streams, which write the played blocks to a `PlaybackReference` at `outputBufferDacTime` and read it in `EchoCancelledInput` at `inputBufferAdcTime`, logging once how far the two streams' clocks differ. Each playback span's log line counts dropouts (input overflow, input underflow and output underflow callbacks); an output underflow logs a WARNING as a speaker underflow and the microphone callback receives the input flags only. Every stamp adds the resampler's held-back samples, and the separate-streams path stamps each callback's first sample at its `inputBufferAdcTime`. `JarvisTools` catches a handler's exception, logs it with the tool's name and arguments and returns `The tool failed: <message>` as the result. `SpeakerCorrector` corrects each labelled segment once, with the first turn that holds it, so turns that share an utterance move together. `SpeakerLabeller` labels each complete sentence from its own audio across its pauses, and every other piece is unknown.

**Reason:** Denis's second live test removed 5-17 dB of Jarvis's voice against 40-63 dB offline; the dumps show the echo delay moving by up to ±9 ms within a reply while the two streams' clocks were matched by Python, and 20 positive re-anchors (D-463, D-464). One duplex stream fixes the played block to the recorded block by construction (offline: 46.4 dB second-half ERLE on the normal-volume session). The "write failed" claims were a `LostWriteError` from duplicate segment ids in one correction batch, invisible because the tool raised past the log. After a cut-in Denis pauses about a second before he goes on, and a 0.19 s "So" carries no voice to identify; D-468 states the sentence rule (extends D-454).

**Status:** decided by the orchestrator

## D-466 A role runs on a full Claude model id; System 1 may run on Sonnet 5

**Date:** 2026-11-22

**Decision:** which model strings `claude.roles.*` accept and whether System 1 may run on Sonnet 5.

**Chosen option:** a role's model is `haiku`, `sonnet`, `opus` or a full model id matching `claude-[a-z0-9.-]+`, validated once in `ClaudeConfig`; `ClientFactory` passes the string to the SDK as the session's model, and the UI and logs print it as given. Denis allows `claude.roles.responder: claude-sonnet-5` with `responder.thinking: disabled` for System 1. The shipped defaults stay `sonnet` and `adaptive`.

**Reason:** research/notes/r11_fast_replies.md, "Sonnet 5 as System 1" (nine parallel sessions, effort medium): Sonnet 5 with thinking disabled answers the first text in 1.04 s median (max 1.79 s) on long dictations and 1.15 s (max 3.06 s) on short turns, against 4.20 s (6.36 s) and 2.46 s (5.26 s) for Sonnet 5.5 adaptive; thinking tokens are 0; the right action is taken in 17 of 18 turns against 18 of 18; 0 of 36 replies carry markdown or recaps. Sonnet 5 loses the referent of "yes please", picks the wrong session or email more often, and once calls a tool the session lacks.

**Status:** decided by Denis

## D-467 The name is heard in the canceller's output and learned from the owner's corrections and interrupts

**Date:** 2026-11-22

**Decision:** how Jarvis hears its name over its own voice and how the lexicon learns the forms the speech model gives it.

**Chosen option:** `EchoCanceller` runs AEC3 with echo cancellation and the high-pass filter on and noise suppression off. While Jarvis speaks, `MutedNameSearch` matches with `bare`, so a window that spells the name wakes without a punctuation rule, as D-436 states; outside playback `listen.wake` decides. `ForegroundGate` admits speech by `foreground_margin_db` and `min_speech_dbfs`; `audio.owner_margin_db`, the owner voice score it read and `OwnerVoice` leave. `AliasGuard` takes `listen.name` and gives its term `lexicon.name_max_distance` (0.8) in place of `alias_max_distance` and accepts spans the owner typed, so an owner correction of the name (`correct_now`) becomes an active alias. `MutedNameSearch` publishes each batch window judged during playback without a hit as `NameWindowHeard`; `InterruptRecorder` keeps those windows per reply and, on a `NameHeard` or a key `StopRequested`, hands them with the window that worked to `LexiconCurator.hand`. The next light-tier pass sends them to the curation model as `[Interrupt]` blocks; the model judges which garbled forms were attempts at the name, and `InterruptApplier` stores each through the guard as an owner alias with signal `owner_repeated`. Code gathers and hands over; every alias decision is the model's. The `relabelled` field of `SpeakerLabel` and its band rule leave.

**Reason:** research/notes/r11_echo.md, "Name detection during double talk": on dump 20261122-185925 Parakeet catches 4 of 5 attempts through AEC3 with suppression off against 1 of 5 on the app's cleaned output; the quiet dumps show no name; the foreground gate held an owner score in about 16 of 300 decisions, so the owner margin almost never decided. The guard refused "0.67 from Jarvis" by `alias_max_distance` and a form the owner typed.

**Status:** decided by Denis; revises D-463 (canceller options) and extends the lexicon decisions.

## D-468 Speakers by sentence, unknown pieces, and the commit that waits for labels

**Date:** 2026-11-22

**Decision:** how speaker identity follows the words of a turn.

**Chosen option:** `SpeakerLabeller` labels each complete sentence (a word ending in `.`, `?` or `!`) once, from the sentence's own audio joined across its pauses, as the owner, a known person or a new guest; a sentence is complete when its last word ends within 0.2 s of the audio received, and a sentence end within 0.2 s of the previous one is the same sentence. A guest is created from a sentence of at least `people.short_run_s`. Every other piece is unknown: the unfinished tail after the last sentence end joins the nearest labelled sentence's run, and a complete sentence the gallery matches to nobody forms its own `HeardRun` with no person, band `unknown` and the display of the nearest label, so the transcript shows it beside that line. `OwnerTurn` refuses a turn that holds a run ending in a sentence mark which is not the owner's at band `known` or `tentative`, whatever its length; the owner's fragments and his short "Yes." after a read-back (owner `tentative` by the addressee rule) pass. `SegmentSplitter` embeds each sentence's audio as one run. `CommitSequence` starts the reply at once on the runs as they stand (early-reply adoption reads words and audio coverage); it awaits `SpeakerRuns.settled`, which resolves when every sentence of the utterance's final is labelled or after 1.5 s, before it writes the turn records with their speakers. Every owner check (`OwnerTurn`, the approval confirmation, the `asked` rule, write grants, the memory tools' present speakers) awaits `SpeakerRuns.written`, bounded at 1.5 s, before it judges the turn's settled runs. `AliasGuard` gives the name's single-word aliases `lexicon.name_max_distance` (0.8); a span of several words keeps `lexicon.alias_max_distance` and the ordinary rules.

**Reason:** Denis's design: speaker identity follows sentences, never pauses. A guest's short "Delete it." beside the owner's sentence must refuse an owner-gated tool; a mark that first appears in the final transcript must label before the commit reads it; "are we", "a virus", "the service" and "our base" sit 0.67 to 0.71 from "Jarvis" and stay refused as aliases of the name.

**Status:** decided by Denis; revises D-465 where it names the tiny-run and name-clip rules.

## D-469 A voice over Jarvis stops him

**Date:** 2026-11-22

**Decision:** how Jarvis is interrupted by voice.

**Chosen option:** an explicit exception to D-445's queue-versus-interrupt design (Denis): while Jarvis speaks the room is assumed quiet and any voice above the foreground gate for `audio.barge_in_ms` (300, raised by Denis from 100) interrupts; voiced time accumulates across short gaps, so the barge fires when the VAD has marked `barge_in_ms` of speech within a sliding window of `BARGE_WINDOW_S` (1.0 s, echo dump 20261122-220226 where the canceller carves a voice into 64-416 ms bursts) and the gate admits it, and the utterance keeps its audio from the first burst. `SpeechInput` runs the echo-cancelled blocks through the ordinary path during playback, holds out the first 600 ms of each playback span (`OPENING_HOLD_S`, from the first block after `set_echo_listening(True)`), and publishes `VoiceBargeIn` once the utterance holds `barge_in_ms` of speech that `ForegroundGate.admits`; `TurnController` takes the turn at the onset. Speech that was noise or meant for someone else reaches System 1 as a garbled turn and System 1 carries on, learning from corrections. This replaces D-436's name-only rule and D-467's interrupt half (`InterruptRecorder`, `InterruptApplier`, `NameWindowHeard`, `BargeInDetector` and the `voice_barge_in`, `vad_barge_in`, `barge_in_min_ms`, `barge_in_min_words` settings leave); `MutedNameSearch` serves waking from mute only. `audio.self_duck_db` and `SelfDuck` leave with the player's gain ramp. `audio.noise_suppression` (false) sets the canceller's noise suppression.

**Reason:** research/notes/r11_echo.md "Double talk II": 7 of 8 interruptions at 100 to 200 ms and zero VAD starts on Jarvis alone; the canceller leaks the opening of each reply (echo dumps 20261122-203601 and 20261122-203545 fired at 0.35 s and 0.42 s), so the first 600 ms are held out; plans/r11_bargein_proof.py replays the dumps through `SpeechInput`.

**Status:** decided by Denis; revises D-436 and D-467.

## D-470 Global keys for interrupt and mute

**Date:** 2026-11-22

**Decision:** keys that work from any app.

**Chosen option:** interrupt is Option+Command+` (physical key code 50, the key left of Z on Denis's ISO keyboard) and mute is Control+Command+M (code 46); both are configurable in `ui.global_keys` and apply in every app. The route is Carbon `RegisterEventHotKey` in a helper process (`jarvis.hotkeys.hotkey_host`, the `panel_host` pattern): it needs no Accessibility or Input Monitoring permission and keys by virtual key code, so it fires under every keyboard layout. The registration is exclusive; a clash with another app's hot key is logged by name. The defaults leave Control+Option (VoiceOver's modifier pair) and this Mac's `com.apple.symbolichotkeys` free. The in-app mute key binds the characters the physical M key types in every enabled layout.

**Reason:** research/notes/r11_hotkeys.md (`--check` returned noErr for both keys; no key was pressed).

**Status:** decided by Denis.

## D-471 The character is one essay, written by `jarvis init` from a preset

**Date:** 2026-11-22

**Decision:** `config/personality/core.md` is one essay with no required headings, written by
`jarvis init` from a tracked preset; every reader of it takes the whole text.

**Chosen option:** the first preset is `config/presets/jarvis.md`, Denis's approved essay below a
front matter of the known mishearings of the name (Jervis, Narvis, Garvis, Darvis, Charvis) and a
title line. `jarvis init [--preset FILE]` writes the essay to `core.md`, writes
`config/personality/probes.yaml` with one Sonnet pass (role `personality`) whose file opens with
the SHA-256 of `core.md` and is kept while that hash holds, plants the aliases as active owner
aliases of `listen.name` through `AliasGuard`, and runs `CharacterSeeder`, which reads six to ten
starting traits from the essay with one Sonnet pass and stores them once per hash of `core.md`; a
changed `core.md` re-seeds as `denis_edit` revisions at the next start. A second run writes the
same files and asks Claude nothing. `core.md` and `probes.yaml` are gitignored; a missing
`core.md` is a preflight error naming `uv run jarvis init`. `CoreCharacter.text` fills `{owner}`
and `{name}` at each read; the session prompts, the probe suite, the candidate header and the
revision check carry the whole essay, and the concern list takes each paragraph as
`K-commit-<n>`. `character.constitution_sections` and `character.seed_section` leave the config;
`character.seed_budget_usd` (1.00) caps the two passes.

**Reason:** Denis approved the essay as the first preset (plans/r11_preset_default.md); the
evolving layer starts from traits the essay states.

**Status:** decided by Denis.

## D-472 The realtime audio path runs in its own process

**Date:** 2026-11-23

**Decision:** the duplex `sounddevice` stream, its two `soxr` resamplers, the `EchoCanceller`, the
16 kHz sample counter with its ADC stamps and the timing checks run in a child process whose only
Python work is the audio callback.

**Chosen option:** `DuplexProcess` starts `sys.executable -m jarvis.audio.duplex_child` with
`subprocess.Popen`. Three single-producer single-consumer `SampleRing`s in shared memory cross the
boundary: played 24 kHz samples (main to child), 10 ms frame records of near, reference, cleaned,
stamp, dropouts and input flags (child to main), and timing anomalies (child to main). The child
writes one byte to a tick pipe after each callback; the main process's `duplex-ticks` thread wakes
on it, drains the rings, feeds `EchoSpans`, delivers 512-sample blocks to the microphone callback
and runs the player's callback until the play ring holds `LEAD_S` (0.1 s) ahead of the speaker.
Control is the child's stdin (one JSON spec line, then EOF ends the child) and stdout (one JSON
line: opened, failed, or an error at exit). The child ignores SIGINT, freezes and disables its GC
after setup and takes no lock. A child that exits outside `close` logs one ERROR and `DuplexAudio`
falls back to separate streams in the main process, the fallback a refused duplex stream takes.
`jarvis/audio/__init__.py` exports `SpeechInput` lazily, so `python -m jarvis.audio.duplex_child`
loads numpy, `soxr`, `sounddevice` and `livekit.rtc` (about 59 MB peak RSS with the canceller
built); a spawned `multiprocessing` child re-runs the parent's `__main__` (`jarvis.cli`, 274 MB
with mlx and onnxruntime) and is therefore replaced by the module launch. The player's callback
runs up to `LEAD_S` before the speaker; the child references the samples it actually played. A
`gap` anomaly (the speaker played zeros for a short ring) and an `overrun` anomaly (a lost
microphone frame) join the `audio timing` line.

**Reason:** research/notes/r11_audio_process.md: spans where the owner speaks over playback carry
late callbacks of 40 to 56 ms and DAC steps of 30 to 56 ms while the clean span carries none; the
main process runs the event loop, Parakeet, the speaker labeller and Pocket TTS beside the callback.

**Status:** decided by Denis; the launch, the exit handling and the separate streams in the main
process are replaced by D-473, where the audio process is the audio helper and runs both stream
modes.

## D-473 One toolkit for Jarvis's helper processes

**Date:** 2026-11-23

**Decision:** every helper process that streams events to Jarvis starts, reports ready, restarts
and stops through one small package, `jarvis.helpers`; the hot-key host is its first user.

**Chosen option:** `Helper(name, module, spec, log_path, on_ready, on_failed, on_event, on_wake)`
runs `sys.executable -m <module>` through `HelperProcess` (spec line on stdin, `ready` or `failed`
line on stdout within `READY_S` 10 s, one reader thread over stdout and an optional wake pipe,
`close` by closing stdin). The first `start` raises `HelperError`; an unplanned exit restarts the
helper on the reader thread; the third exit within 60 s (a restart that fails to report ready
counts) leaves it stopped with one ERROR and `on_failed`, wired to `Startup.fail`, which publishes
`failed` for the system `hotkeys` and shows its detail on the status bar through `EventBus.call_soon`.
`HelperChannel` is the helper's side and imports the standard library only. The hot-key host runs on
`ctypes` and Carbon `RunApplicationEventLoop` with no `NSApplication`, PyObjC, pydantic, loguru or
numpy; `jarvis/helpers/__init__.py` and `jarvis/hotkeys/__init__.py` export their class lazily.
`hotkey_host --check name=combo ...` keeps its output and exit code.

**Reason:** research/notes/r11_helpers.md: `import jarvis.hotkeys.hotkey_host` before the change
86.2 MB peak, 561 modules; after it 23.1 MB peak, 79 modules; the running host 26.8 MB (`ps rss`).

All audio runs in the audio helper: `DuplexAudio` runs `Helper("audio",
"jarvis.audio.audio_helper", spec)` with a wake pipe, and the main process has one audio path
through the rings. The helper opens one duplex stream on `DuplexChild`; on a `PortAudioError` it
opens a 24 kHz output stream and a 16 kHz input stream on `TwoStreamChild`, which writes the same
frame and anomaly records (the reference read through `PlaybackReference` at each frame's ADC
time, a `CLOCKS` anomaly with the two clocks' difference), and reports `ready(mode="separate")`;
refused twice, it reports `failed` with both errors. The three rings belong to the main process
and outlive a restart: a crashed helper restarts within the toolkit's budget, attaches the same
segments and continues at their positions; the dropout count carries an offset per run. The third
exit within 60 s reports the `microphone` system failed. `audio.echo_cancel: false` runs the same
helper with AEC3 off (`EchoCanceller(noise_suppression, echo_cancellation)`). `SampleRing` lives
in `jarvis.helpers`. `JarvisApp`'s `input_stream` and `output_stream` default to `None`, which
runs the helper; given factories (the voice harness) serve `SpeechInput` and `SpeechOutput`
directly. The helper's stderr goes to `data/logs/audio.log`. `import jarvis.audio.audio_helper`
peaks at 51.7 MB with 398 modules and loads no mlx, onnxruntime, torch, pydantic, loguru or
`speech_input`; 59.9 MB with the canceller built (research/notes/r11_helpers.md).

**Status:** decided by Denis; packages 1 (toolkit and hot keys) and 2 (audio) implemented, live
acceptance pending: a press delivered to the process through `RunApplicationEventLoop` with no
`NSApplication`, no Dock icon, the restart after `kill -9` of each helper, playback resuming
mid-reply after a restart of the audio helper, and a Bluetooth pair in separate mode.
`PanelClient` keeps its own asyncio launch and restart code: its helper reads a stream of
commands on stdin and answers each by `seq` within `show.ack_s`, starts at the first `send`, is
killed at a missed deadline or a cancelled start and starts fresh at the next `send`; the
toolkit's helper reads one spec, treats the end of stdin as its close and restarts itself within
a budget.

## D-474 Second thoughts, spoken labels, short sentences and the reply opening

**Date:** 2026-11-23

**Decision:** four refinements Denis asked for after testing the audio helper.

**Chosen option:**
1. A `second` thought from System 2 reaches System 1 at once only while a reply is live: it cuts in while Jarvis speaks (`reflection.cut_in`) and steers the reply while the responder generates. While the owner speaks or pauses, and while Jarvis listens or idles, it rides with the owner's next query, as the riders deliver items once (D-457). A stopped Jarvis stays quiet until the owner speaks again.
2. The transcript names a spoken turn by its speaker label: a turn recorded before its label settles shows `Unknown`, and the row takes the settled name when `SpeakerLabelled` arrives. `You` names typed lines alone; the live and provisional rows show the utterance's latest label, else `Unknown`.
3. A complete sentence no label holds and shorter than `SHORT_SENTENCE_S` (1.0 s, `turns/speaker_runs.py`) joins the run of the next word a label holds, else of the previous one; short sentences never join each other, and a transcript with no labelled word stays `Unknown`, so an unplaced "Yes. Do it." alone fails the owner check. The length is a property of the voice embedder, so it is a constant.
4. Voice barge-in hears a reply from its first block: `OPENING_HOLD_S` is gone, and `set_echo_listening(True)` clears Silero's recurrent state.

**Reason:**
1. Denis: a second thought that wakes Jarvis after the owner stopped him speaks against the owner's wish; at idle the thought loses nothing by riding with the next turn.
2. A turn recorded before its label (the reply starts at once, D-468) printed under the `You` fallback and was never renamed.
3. A sentence under a second ("Jarvis.") gives the embedder too little audio to place; the neighbouring sentence the embedder placed is the better guess, and short sentences with no placed neighbour keep `Unknown`.
4. Measured on 24 echo dumps from the audio helper (2026-11-23, research/notes/r11_helpers.md): the cleaned stream's first 0.6 s of each reply sits at -44 to -83 dBFS with fresh-state Silero at most 0.58 on two blocks, 64 ms against the 300 ms barge-in sum; the leak the hold covered came from the in-process canceller re-adapting after timing slips. Silero's state carried from loud speech held a quiet voice under the VAD threshold (live replay: 1 of 24 quiet attempts fired, 7 of 24 with the reset).

**Status:** decided; revises D-469 (opening hold) and D-468 (labels).

## D-475 Jarvis follows the conversation in real time (K/O)

**Date:** 2026-11-23

**Decision:** System 1 hears the room as one continuous session. Each pause appends only the words
said since the previous one (a piece), nothing sent is taken back, and code decides one thing:
whether System 1's speech sounds when the floor is free.

**Chosen option:**
1. `Responder.listen` sends a piece: through `SdkSession.append` into the running generation while
   one of its tool calls runs, as an interrupt plus a new query while the generation writes, as
   a new query when none runs. Replies to pieces are `listening` replies whose sentences wait;
   `mind` releases the reply of the committed utterance, `yield_floor` returns it to listening,
   and the next message after superseded speech opens with a `[Listening]` line.
2. A tool call of a listening reply runs at once (`JarvisTools.hold` is gone). An act of an open
   utterance writes the words sent so far as an act turn (`CommitSequence.act`), and the call
   answers that turn through `on_act`; `OwnerTurn` judges the runs that overlap a turn's span.
3. The seven departures from the approved design: (a) the interrupt fires when the next piece is
   ready to send, at its pause, so the sentence before a tool call is kept; (b) an act splits the
   utterance into turns; (c) a voice commit leaves held items for the idle reply (revises the
   commit half of D-445); (d) typed lines wait while the owner's spoken utterance pauses;
   (e) a reply whose first act is a tool call keeps the utterance open (`user_thinking`) until a
   speech sentence waits or `silent_close_s` passes; (f) speech in a speaking state while nothing
   plays takes the floor at its first word (revises D-445 and D-446 for the thinking phase);
   (g) a listening exchange publishes when it said or did something and hands its context lines
   to the next one otherwise.
4. The act turn is written from the speaker labels as they stand: `SpeakerLabeller.settled` waits
   for the `FinalTranscript` that the commit publishes, so a wait at an open utterance reaches
   its 1.5 s limit.
5. `Responder.origin` reads the open conversation from `ConversationStarted`, so an act in the
   first utterance of a conversation names it.
6. `MindActivity(generating, tool)` reports System 1's activity for the status bar.

**Assumptions (A1-A12) and sources:** A1-A4 `scratchpad/steer/steer.py` (Sonnet 5.5 adaptive,
Sonnet 5 thinking off); A5 the logs and database of this Mac (89k cache tokens and 6.4k created per
query, $0.039 per query, 4.3 pauses per committed turn, tool answers median 0.25 s and p90 3.0 s);
A6-A9 measured on 2026-11-23 in `research/notes/r11_ko_sdk.md`: the echo of an appended prompt
precedes the result of the turn that reads it; after an interrupt an appended prompt runs as one
new turn with one merged echo; the tool-start event reaches the reader 0.15 s before the handler
runs; a prompt appended at the tool start joins the same turn. A10 awaits the replay run; A11
`ExchangeRecorded.turn_id` has no reader; A12 `message_task`, `cancel_task` and `relaunch_task`
serve corrections and cancellations.

**Reason:** Denis's vision: Jarvis follows the conversation as it happens, acts on an instruction
when it is complete, and stays quiet until the floor is free.

**Status:** K1 and K2 implemented; K3 (status bar) and the replay (R) follow. Live check
(`tests/brain/test_live_responder.py`, thinking off): a piece appended during a slow tool is
answered in one responder run on `sonnet` and `claude-sonnet-5`; after an interrupted generation
`sonnet` answered as unspoken in 2 of 3 runs and `claude-sonnet-5` as said in 3 of 3.

## D-476 Transcription mode and the on and off sounds

**Status:** accepted, 2026-11-23.

**Decision:** transcription mode types everything the microphone hears at the owner's cursor while
Jarvis is muted. Control+Command+Z (`ui.global_keys.transcribe`) toggles it, and System 1's
`transcribe` tool starts it on the owner's turn, as the gate closes at the end of that reply. The
mode runs on the ordinary speech path: the listening gate stays closed, so Jarvis counts as muted on
screen, for the cues and for the mute key, while `SpeechInput.set_transcribing(True)` takes every
utterance on the ordinary path with the foreground gate holding none back. The pieces the utterance
tracker builds at each pause, aligned word by word against the words already sent and completed from
the final transcript at `turns.silent_close_s`, go to `Transcription.take` in place of System 1,
which receives no turns; the mode at the moment a pause opens decides where that pause's piece goes.
`take` pastes each piece through `TextTyper.transcribe` with one trailing space, and the text stays
on the clipboard. A piece is held back only where Accessibility clearly reports something other than
text in focus: a focused element with a non-text role (button, list, outline, table, browser, menu,
image, window) or a Finder view; an editable answer, a web area, a group, no focused element, a
timeout of 0.5 s and every other answer put it in. The text goes in by Command-V posted as Quartz
keyboard events to the session tap, the front app checked before and after the clipboard write;
System 1's `type_text` shares this path. Chromium browsers (Chrome, Chromium, Brave, Edge, Arc, Dia,
Vivaldi, Opera, Comet, their channels and web apps) get a text with no line break or control
character of at most 2,000 UTF-16 units typed instead, as keyboard events carrying chunks of at most
20 units posted to the browser's process, after OpenWhispr's `macos-fast-paste.swift`. A piece with
nowhere to go joins a collection that sits on the clipboard whole, for one paste later; speech that
starts more than `listen.transcribe_collect_s` (30 s) after the previous piece starts a fresh
collection. A piece holding the owner's name by the comma rule (`listen.wake`), in a sentence the
foreground gate admits, ends the mode and opens the gate: the words before the name paste, and his
turn for System 1 starts at the name; a name the foreground gate refuses is pasted. Ending the mode
by the key pastes the open utterance's words no piece carried, drops it and returns the speech input
to the muted path, the gate still closed, and then puts the clipboard collection in at the cursor
through the same path and clears it, leaving it on the clipboard where the focus is clearly no text;
every opening of the gate ends it. The tool on a gate that is closed already starts the mode at
once.

The cues follow the owner's switches: `Cues` plays the on sound (`listen.wake_sound`, Glass by
default) when the name or the mute key opens the gate and when transcription starts, and the off
sound (`listen.off_sound`, by default `derived`: the on sound resampled a minor third lower at every
start) when the mute key closes the gate and when the key or the tool ends transcription. The gate's
other closings play nothing, and a resumed mute closes the gate with reason `resume`, so one switch
plays one sound.

**Why:** the owner wants a dictation transcriber in any field while Jarvis stays quiet, and a sound
for each switch he makes; a single note a minor third lower reads as the inverse of the on note for
any one-note sound. The muted path's segments lose the start of long dictation and drop sentences
after short pauses, and the ordinary path's word-aligned pieces carry every word once.
## D-477 The lean Jarvis

**Status:** accepted, 2026-11-26.

**Decision:** Jarvis is one listening, speaking System 1 session on the owner's Mac that acts
through the Mac tools and hands long work to Claude Code subagents. The packages `reflection`,
`workers`, `cores`, `panel`, `show`, `heartbeat`, `lessons`, `character`, `sleep`, `night`,
`findings`, `places`, `wiki`, `vision` and `people` leave with their wiring, config sections,
prompts, contracts, tests and documentation; the UI holds the brain and transcript views. Every
voice is the owner's: `SpeakerRuns` makes each final one run of the owner. `OwnerTurn` reads the
owner's answer to a read-back as the latest user turn since it. `intentions/` stays and carries
Jarvis's own reminders beside the Reminders app. The full design lives at the tag
`full-jarvis-2026-11-26`.

**Why:** a day of real work showed the instant answers in place as the value and System 2, the
workers, the panel and the passes as interruptions and tokens; the owner chose subtraction on a
branch with the full version tagged.

## D-478 System 1 carries the full Mac set behind ToolSearch

**Status:** accepted, 2026-11-26.

**Decision:** `MacTools.tools()` returns every tool of every switched-on app set, and System 1's
`jarvis` server serves them beside the screen, transcription, `mute`, `reload`, intention and
Claude Code session tools. With `responder.tool_search` on (the shipped default) the session sets
`ENABLE_TOOL_SEARCH=true` and holds `ToolSearch`, so each schema loads when System 1 first reaches
for it. Every tool runs at once except sends: a send tool stages its send through `ApprovalGate`
and returns the full read-back as its tool result, and the owner's next yes, typed or spoken,
releases it through `confirm_action`. Delete runs at once.

**Why:** System 1 acts on the Mac itself, and on-demand loading keeps the session prompt small
while the whole tool set stays in reach.

## D-479 One read boundary, writes under auto, the foreground gate for barge-in

**Status:** accepted, 2026-11-26.

**Decision:** one `ReadCheck` on Jarvis's root and deny list answers every Mac tool's read and
write, by the same rules as the session's `FolderPolicyHook`. Under `claude.permissions: auto`
System 1's session opens in auto permission mode and writes in the folders of
`responder.write_folders`; under `safe`, or with the list empty, it reads only. `ForegroundGate`
stays as the level check of voice barge-in: speech over playback that it admits for
`audio.barge_in_ms` publishes `VoiceBargeIn`.

**Why:** results land as editable files in the owner's folders, the root and deny list stay the one
boundary for every tool, and barge-in needs a guard against residual echo.

## D-495 The transcript is the main view; tool calls are collapsible blocks

**Status:** accepted, 2026-11-26.

**Decision:** the Textual screen opens on the transcript (`VIEWS = ["transcript", "brain"]`). Turns
draw under `Denis` and `Jarvis`; each `[Action]` line of an `ExchangeRecorded` draws as a one-line
block (glyph, tool name, arguments cut to the pane width) that Enter with the view
focused opens to show the result. A click on a block toggles it; Ctrl-O opens every block and, with all
open, collapses every block; the scroll position holds. Tab and Shift-Tab choose the block. The input prompt `❯` sits at
the bottom and keeps focus. The status bar keeps its three slots and the muted and transcribing
marks. The line UI keeps its `You` label.

**Why:** the owner reads a conversation with actions the way he reads a Claude Code transcript.

## D-496 The Brain view draws the parts that remain

**Status:** accepted, 2026-11-26.

**Decision:** the Brain view is the first view and the screen opens on it (`VIEWS = ["brain",
"transcript"]`). The die holds the performance cores, GPU, system cache, enclave, audio ADC and DAC
and power manager. The image processor and clock PLL blocks, their captions and the system-to-block
entries of the cut reflection, heartbeat, vision, maintenance and worker systems are gone.

**Why:** every block shows a part that exists after the cut.

## D-485 The Mac tools as a stdio MCP server

**Status:** accepted, 2026-11-26.

**Decision:** `src/jarvis/mac_mcp/` serves `Mac`'s tools over stdio (`python -m jarvis.mac_mcp`,
script `jarvis-mac-mcp`), built from the same tool classes Jarvis serves in-process. A YAML file
(`--config`) sets the owner, time zone, read and write folders, deny list and the `automation`
switches. A staged send runs inside its own call; the five staging tools (`mail_send`,
`whatsapp_send`, `whatsapp_send_file`, `safari_submit`, `safari_click`) carry `destructiveHint` and
`openWorldHint`, and a Claude Code session lists them under `ask` in its permissions, so Claude
Code's prompt is the owner's yes.

**Why:** every Claude Code session gets the Mac tools, and the owner's yes stays one step before a
send.

## D-486 The Terminal tools

**Status:** accepted, 2026-11-26.

**Decision:** `automation.terminal` serves `terminal_run(folder, command)`, which opens a Terminal
window in `folder` and runs `command` through AppleScript `do script`, `terminal_type(window,
text)`, which enters a line in a window's selected tab, and `terminal_windows`. Every command runs;
the folder must exist. Terminal's scripting needs the Automation permission only.

**Why:** Claude Code and any shell command start from Jarvis's voice, and `do script` needs no
Accessibility.

## D-487 Safari upload through the page

**Status:** accepted, 2026-11-26.

**Decision:** `safari_upload(tab, path, selector)` reads the file under the read rules (up to
20 MB), sends it in base64 chunks of 192,000 bytes, one `do JavaScript` call each, into a page
buffer, builds a `File` in a `DataTransfer`, assigns `files` to an `input[type=file]` and
dispatches `input` and `change`; any other element receives `dragenter`, `dragover` and `drop`.
The tool reads the input back and compares name and size. Tests run the page scripts under node with stub pages.

**Why:** the page route works with Safari in the background and needs no Accessibility.

## D-490 Transcription v2: the collection, the caret, sessions, joins and the key tap

**Status:** accepted, 2026-11-26.

**Decision:** the clipboard collection lives in `Transcription`: the next piece that finds a
field goes in with the collection in front of it, and the collection clears. Each piece goes into
the field `TextTyper.focus` reports; a session is one field (app and Accessibility element), a
different field starts a new session, and the same field continues it. `TextTyper.insert`
collapses a non-empty `AXSelectedTextRange` to its end before the paste and holds the piece back
where the selection stays. A piece that starts with a lowercase letter after a session piece
ending in one full stop continues a sentence the transcriber split at a pause: `TextTyper.replace`
puts the last piece, its full stop dropped, joined with the new piece, in place of the last
piece, while that field holds the focus with the caret and no selection right after it and no
`OwnerTyped` or `FieldFocused` came since. The replace sets `AXSelectedText` over the piece's
range where the field takes it (amended by D-502). The
hot-key helper runs `KeyTap`, a listen-only Quartz event tap for key downs and mouse downs under
Input Monitoring, written in `ctypes`, and reports `typed`, `paste` (Command-V) and `focus`
(a click); every event `TextTyper` posts carries `OWN_EVENT` as its source user data, and the tap
skips those. A tap that cannot start reports `off`. Input Monitoring access and the request path follow D-502.

**Why:** every word heard reaches the field once and in order, and Jarvis edits only text it
pasted and the owner has left alone.

## D-498 One memory file, read whole, kept by a memory pass

**Status:** accepted, 2026-11-26. D-510 amends the model, the reply, the cap and the start and
shutdown timing.

**Decision:** `data/memory/MEMORY.md` holds everything Jarvis remembers about the owner, and
`CoreLayers` places it whole under "## My memory" in every System 1 session prompt, after the
home section. `MemoryPass` runs on the `memory` role (Sonnet, effort medium, no tools) at
shutdown within `memory_file.shutdown_timeout_s`, at each handover as the summary is folded, and
at start, where it catches up turns a cut-short pass left and System 1's session waits for it up
to `memory_file.start_timeout_s` before it opens, the rest running on in the background. Each run reads the kept turns after
the stored `memory_pass.last_ts`, the latest `memory_file.max_turns`, and rewrites the file
whole: it adds, edits, merges and deletes lines, within `memory_file.max_chars`; a reply over the
cap goes back once to be shortened. The file has three sections with three rules. Facts hold what
stays true until it changes (people, projects, the owner's devices and their specs, decisions
taken); the pass edits a fact when it changes and records no one-off event. Standing preferences
hold each preference with its scope ("when designing CAD"); a preference enters when the owner
states it as standing ("from now on", "always", "I prefer") or when it recurs across
conversations, and a preference about one kind of task goes to that task's skill by the D-499
path. Recent holds at most 15 dated lines (`RECENT_LINES`) on what is going on lately and how it
feels; older lines are condensed, then dropped. `## Corrections waiting for a skill` and
`## Proposed rules` follow. `MemoryFolder.write` refuses a file without these sections in this
order or with a Recent section over its cap. Jarvis acts first unless a standing preference says
otherwise. A stored reply moves the mark; a failed run leaves its turns
for the next.

Seed: `MemorySeed` writes the first file in one Sonnet query from the active facts, preferences,
lessons, stances and notes, the persons and the gist titles of the old database (opened
read-only) and the latest `memory_file.max_turns` turns, condensed to the three sections. It runs
at the first start when `MEMORY.md` is absent, and as `uv run jarvis memory-seed`, which exits 1
when the file exists.

**Why:** System 1 reads the file at session start and after the handover, so a pass at those
moments keeps every session current with one model call per conversation.

## D-499 Learned skills in the shared skills folder, owned by a manifest

**Status:** accepted, 2026-11-26.

**Decision:** the same pass learns from the owner's corrections per kind of task. The first
correction of a kind waits in the memory file under "## Corrections waiting for a skill"; the
second creates a skill from the owner's skill-template (read from `memory_file.skills_dir`,
`~/.claude/skills` by default) carrying both as mistake entries; a skill the pass owns gains one
entry per later correction or stated practice. A pattern
across entries becomes a rule line marked *(proposed)*, listed under the memory file's
"## Proposed rules"; the owner's yes or no in conversation reaches the next pass, which promotes
or deletes it. `data/memory/skills.json` lists the skills the pass created; `MemoryFolder.write`
edits those, creates new ones, and changes any other existing skill only when the reply quotes
the owner's words naming that skill and the words stand in a user turn of the run. System 1
loads the shared folder through `skills.owner_plugin_dir`.

**Amended (2026-11-26):** the skills folder is a git repository. `SkillsHistory`
(`memory/skills_history.py`, used by `MemoryFolder`) commits the owner's uncommitted changes as
`Owner edits` under the repository's default identity at each pass run and before the pass writes
a skill; each skill the pass writes is its own commit, authored and committed by
`Jarvis <jarvis@localhost>`, with the pass's `summary:` on the skill's path line as its message.
A skills folder without a repository logs one INFO line and writes without history; a failing git
command logs a warning and the write stands.

**Why:** every Claude Code session shares the skills, the owner never has to write one himself,
and his own skills change only on his word, enforced in code.


## D-480 Tool calls run at the commit

**Status:** accepted, 2026-11-26. Changes D-475 item 2 and departures (a), (b) and (e).
Superseded by D-491: `CommitHold` is removed and tool calls run the moment System 1 makes them.

**Decision:** `CommitHold` (`sdk/commit_hold.py`) is the first `PreToolUse` hook of the
responder session, for every tool, with a timeout of 600 s. A listening reply arms it at the
start of its query; each tool call of the session's main thread then waits, `ToolSearch` and
subagent calls excepted. The call marks the reply ready with outcome `tool`, which commits the
turn; the commit releases the hold and the call goes on to the session's permission rules. A
piece that interrupts the reply cancels the hold: the waiting call returns the denial "The owner
kept speaking; his next words come in the next message." Act turns (`CommitSequence.act`,
`on_act`), the `user_thinking` hold on a tool call and the append path (`SdkSession.append`)
leave.

**Why:** System 1 thinks while the owner speaks and acts once he has finished. Measured
(`research/notes/r12_listening.md`): a hook holds a call for 75 s, a release reaches the tool in
0.1 s, and a deny reaches the model as an error tool result.

**Amended (D-489):** the hold applies while the utterance has given System 1 fewer than
`turns.interrupt_sentences` sentences; from that count on a listening reply's tool calls run at
once and do not mark the reply ready.

## D-481 The first sentences interrupt; later ones queue

**Status:** accepted, 2026-11-26.

**Decision:** the responder counts the complete sentences of each utterance (`.`, `?`, `!`); a
pause inside a sentence counts its words with the sentence it completes. While fewer than
`turns.interrupt_sentences` (3) have been sent, each piece is sent at once and interrupts a
generation that still writes. From then on pieces queue; at `turns.queue_sentences` (5) queued
sentences they are sent together, and the commit sends what still waits before it releases the
reply.

**Why:** the first sentences shape System 1's reply while he speaks; a long instruction then
reaches it in a few large pieces, each one a cache-warm query.

## D-482 Background subagents and the turns the CLI runs by itself

**Status:** accepted, 2026-11-26.

**Decision:** System 1 holds `Agent`, and the responder session alone runs background tasks
(`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` stays on every other session). `SdkSession.aside()`
reads the stream between queries and sets aside each task notification as `TaskEnded` and each
turn whose `ResultMessage` carries an origin other than `human` as `InjectedReply`; inside an
`ask()`, every message before the echo of the asked prompt goes aside too, so each `ask()` reads
its own answer. A `TaskEnded` publishes `SubagentFinished`, which plays no sound. System 1 decides
from the prompt: by default it replies `<|nothing|>` and keeps the result for when the owner asks;
when his request said to tell him, it tells the result; when it said to ping him, it calls the
`chime` tool (`SelfTools`), which plays the configured on sound (Glass) through `Cues.chime()`,
and replies `<|nothing|>`. When the subagent ended between queries, System 1's reply to it,
written by the CLI's own turn, waits for the floor as a `status` proposal and
`Responder.inject` speaks it as written (a `<|nothing|>` reply speaks nothing); when it ended
during a query, that reply carries the report.

**Why:** long work runs beside the conversation, and the owner's request sets how it reports.
Measured: a subagent that ends
while the session is idle starts a CLI turn with origin `task-notification`; one that ends inside
a running turn reports inside it.

## D-483 The owner's skills and external MCP servers reach System 1

**Status:** accepted, 2026-11-26.

**Decision:** the responder session loads `Skills.plugins()`, the plugin root
`skills.owner_plugin_dir`, for System 1 and its subagents. The owner's Claude Code skills reach it
through a plugin folder that holds one link, `skills`, to `~/.claude/skills`, so the session loads
that skills folder and nothing else from `~/.claude`. Sessions run with
`CLAUDE_CODE_DISABLE_ATTACHMENTS=1`, so the CLI's skill listing is absent; the session prompt
carries "## Your skills" instead: one `plugins:<name>: <description>` line per skill, read from the
front matter of each `SKILL.md`, written at session start and after the handover. `responder.mcp_servers` are served beside
`jarvis` by name (Fusion 360's add-in as `{type: http, url: http://127.0.0.1:27182/mcp}`, set in
`config/local.yaml`); `safe` mode allows each server rule `mcp__<name>`, and under `auto` the
permission classifier judges each call.

**Why:** the memory pass writes its skills into `~/.claude/skills`, and the owner's own tools are
Jarvis's tools. Measured: a session whose HTTP server refuses connection opens in 0.5 s, reports
the server as `failed` and answers.

## D-484 Acknowledge, report progress rarely, close with the result

**Status:** accepted, 2026-11-26. Replaces the lean character line "results, not conversation".

**Decision:** `responder.md` asks for one short acknowledgement before the first tool call, a
short progress line now and then over many tool calls, and one closing sentence with the result.
Quick work is done in place; long work goes to a background subagent with a brief, its result is
named in one line when it finishes and described when the owner asks. Thinking aloud: "Some of
what {owner} says is him thinking aloud. When it is, set the current work aside for that turn and
help him think each part through." `PARADIGM.md` names the one session and its subagents and the
`[Status]` tag.

**Why:** Denis's decisions of 2026-11-26.

## D-488 The send tools check in two steps themselves

**Status:** accepted, 2026-11-26. Replaces the send approval of D-477 (`ApprovalGate`,
`confirm_action`, `drop_action`) and of D-485 (`ImmediateSends`, the client's `ask` rule).

**Decision:** `mail_send`, `mail_redirect`, `whatsapp_send`, `whatsapp_send_file`, `safari_submit`
and a `safari_click` that submits a form take an optional `confirm` code, through one
`SendApproval` (`mac/send_approval.py`) that `Mac` builds for Jarvis and for the stdio server. A
call without `confirm` returns the full preview and a one-time code bound to the tool and exactly
that preview, valid 10 minutes. A call with the matching code sends once and answers the outcome;
an unknown, used, expired or mismatched code refuses and is spent. The tools carry
`destructiveHint` and `openWorldHint`, and each description tells the caller to send only after
the owner asked for the send, to show him the preview and to call again with the code after his
yes. System 1's prompt carries the same rule. Delete and every other tool run at once.
`mail_redirect` sends in the owner's name and joins the four tools.

**Why:** the check lives in the tool, so every client gets it with no client-side rule and no
state in Jarvis.

## D-489 Tool calls wait for the third sentence

**Status:** accepted, 2026-11-26. Amends D-480. Superseded by D-491.

**Decision:** a listening reply arms `CommitHold` when it starts or returns to `listening` while
fewer than `turns.interrupt_sentences` (3) sentences of the utterance have been sent; from the
third sentence on the hold stays open and each tool call runs at once while the owner speaks.
Held calls are released by the commit and denied by a new piece as in D-480. A call that runs at
once leaves the turn's commit to the owner's pause.

**Why:** tools run while the owner is still talking; the 3 and 5 sentence rule sets how eager they are.

## D-491 Tool calls are never held

**Status:** accepted, 2026-11-26. Supersedes D-480 and D-489 in their hold.

**Decision:** `CommitHold`, its `PreToolUse` hook, `HOLD_TIMEOUT_S`, and every arm, release and
cancel path leave the code, with their config, docs and tests. A tool call of a listening reply
runs the moment System 1 makes it, while the owner talks or after. The 3 and 5 sentence rule
(`turns.interrupt_sentences`, `turns.queue_sentences`) is unchanged and sets what System 1 has
seen when it acts. The first tool call of a listening reply marks the reply ready with outcome
`tool`. `config/prompts/responder.md` carries the rule for acting: with each piece of his speech
System 1 judges whether the instruction is complete enough to act on or whether he is still
building it, acts once it is complete, and takes no actions after a request to hold off until
he says to go ahead.

**Why:** the sentence rule fixes what System 1 has seen when it acts, and the prompt decides
whether it acts.

## D-492 An unheard reply leaves the session by a fork rewound at the owner's onset

**Status:** accepted, 2026-11-26. Amends D-481 and the `[Listening]` line of the listening reply.

**Decision:** the `responder` role persists its session transcript: its options carry neither
`--no-session-persistence` nor `CLAUDE_CODE_SKIP_PROMPT_HISTORY`; every other role keeps both.
`SdkSession.point` holds the session id and uuid of the latest main-thread assistant message, and
`SdkSession.tasks` the tasks the CLI process runs. Each query records its framed text (`sent`) and
the session's point when it started (`anchor`) on its `Reply`. `Responder` reads `SpeechStarted`
on its own bus subscription. At an onset, while a listening reply has sent its query, released no
unit, run no tool call, and writes or holds speech, and the live session runs no background task,
`SessionFork` (`brain/session_fork.py`) opens `ResponderSession.fork(anchor)`: the same settings
with `resume`, `resume_session_at` and `fork_session=True`, beside the live session. A piece that
supersedes the reply (one of the first `turns.interrupt_sentences` sentences, or the
`turns.queue_sentences` flush) takes the open fork: the reply is cut, the fork becomes the live
session under the same job id, the old session closes in the background, and the piece's query
repeats the reply's `sent` text ahead of the piece's speech, with no `[Listening]` line for that
reply. The turn-context `[Said aloud]` ids of the reply's query return to the session prompt's
pending set. A fork still opening at the piece is discarded and the piece takes the `[Listening]`
path; a fork is discarded when its reply is released, when an injection or turn query clears the
reply, and at rotation. A released reply, played in part or not at all, keeps the `[Said aloud]`
fact path. Each fork logs at INFO its onset and rewind uuid, its time to ready, its use with the
switch time, and its discard with the reason and age.

**Why:** the owner's speech supersedes most unheard replies, and a session that never held the
reply answers his words alone. Measured (`research/notes/r12_rewind.md`, `r12_onset.md`, and the
addendum there): the fork is ready in 0.33-0.39 s, inside the 0.46 s minimum from onset to piece;
the switch takes 0.01 s; 2% of onsets with a reply present bring no piece.

## D-500 Off the record, taught words and silent turns stay out of memory

**Status:** accepted, 2026-11-26. Extends D-498.

**Decision:** System 1 holds two tools beside its others, served through `Brain`'s `extra` hook by
`MindBuilder`. `off_record` (`RecordTools`, `brain/record_tools.py`) takes the conversation off
the record: with `on` true it marks the asking turn and opens the turn log's span on the
conversation (`TurnLog.begin_off_record`), after which `TurnLog.append` stores every turn of that
conversation with `off_record` set; with `earlier` true the two turns before the asking turn join;
`on` false ends the span, and a new conversation starts on the record. `kept_turns` leaves
off-record turns out of `MemoryPass`, `MemorySeed` and every other pass. `lexicon_correct`
(`LexiconTools`, `brain/lexicon_tools.py`) calls `Lexicon.correct_now(heard, meant)`: `meant`
becomes an active term with source `correction` when its spelling is new, `heard` an active owner
alias of it at confidence 0.9 (`LexiconStore.upsert_alias`), and the matcher reloads; a `heard`
that is a single ordinary word or spells a stored term stays as heard. A reply of `<|nothing|>`
marks the user turns it answered off the record (`CommitSequence`, `TurnRecorder.withhold`), so
speech meant for someone else stays out of memory; `memory_pass.md` states that the memory
records what the owner said to Jarvis and about himself.

**Why:** the full Jarvis (tag `full-jarvis-2026-11-26`) held both tools; the stored columns and
the lexicon matcher remained after the lean cut. One `off_record` flag serves both kinds of
withheld turn, so every reader of kept turns honours both.

## D-501 The sentence count belongs to the floor; queued pieces wait for a boundary

**Status:** accepted, 2026-11-26. Amends D-480 and D-491.

**Decision:** The responder counts the owner's sentences with `count_sentences`
(`audio/sentence_count.py`): runs of `.`, `?` or `!` before whitespace or the end, where a dot
closing a known abbreviation (e.g., i.e., etc., vs., cf., Mr., Mrs., Ms., Dr., Prof., St.,
approx., incl., and No. before a number, with or without the inner dots and spaces of "e. g.")
counts zero. The count and the queue return to zero when a reply's audio starts playing
(`PlaybackChanged(playing=True)` with an utterance id on the responder's bus subscription;
cues carry no utterance id and publish nothing) and when the conversation ends. A piece queues
once the count reaches `turns.interrupt_sentences` and a listening reply exists, whatever its
utterance. Queued pieces leave at the running reply's next boundary: a tool call in flight takes
them into the running query through `ResponderSession.append` (`SdkSession.append`), where they
join the turn; the first text of the reply (`on_text`) cuts the reply and sends the queue as one
piece; `turns.queue_sentences` (5) and the commit send the queue as before. The reply carries the
utterance of its latest piece, and an appended piece joins its exchange and its `sent` text.
`SdkSession.append` owes one replayed echo per appended prompt and ends the ask at the first
`ResultMessage` once nothing is owed.

**Why:** the owner's flow is the scarce resource. A sentence count that restarts at each
utterance lets a resumed utterance interrupt the reply again; the floor is Jarvis's reply
playing. A tool call is the one moment a prompt joins a running turn (research/notes/r11_ko_sdk.md
A6 and A9, re-checked by the marked `sdk` test in `tests/sdk/test_live_gateway.py`), and the
start of the reply's text is the moment a cut costs nothing the owner has heard. A `No.` outside
the number position ends its sentence, since "no." is also a complete answer.

## D-502 The collection always arrives; joins run only where text is replaced in place

**Status:** accepted, 2026-11-26. Amends D-490. Amended by D-519 (the join).

**Decision:** a piece that lands in a field brings the whole waiting collection in ahead of it,
whatever the collection's age. `listen.transcribe_collect_s` starts a fresh collection only for a
piece that itself collects (no field), and every discarded collection logs at INFO with its
length and age. `TextTyper.replace` sets `AXSelectedText` and returns None where it is unsettable;
`TextField.replaces`, read in `TextTyper.focus` from the settability of `AXSelectedText`, gates
the join in `Transcription`, so Terminal and other fields that refuse the set take each piece in
order with no join. The backspace path and `DELETE_KEY` leave. The hot-key helper's ready line
carries `access` (`CGPreflightListenEventAccess`) beside `tap`; `GlobalKeys` logs
`Key tap: on|off, Input Monitoring granted|missing` once per helper start, sends
`{"tap": "request"}` at the first transcription start while access is missing, and the helper
recreates its tap after the request (`KeyTap.restart`) and reports `{tap, prompted, granted}`.
Each tap event logs `Key tap: typed|paste|focus` at INFO while transcription is on and at DEBUG
otherwise.

**Why:** every word dictated reaches a field in order, and edits touch only text that a field
accepts as an in-place set.

## D-503 The transcript draws the owner as You and the owner's name comes from the owner

**Status:** accepted, 2026-11-26.

**Decision:** the owner's turns draw under `You` in the transcript view and the live text; no
person's name sits in UI code. A blank line precedes each turn whose speaker differs from the
previous entry and the first tool block after a turn; the blocks of one turn stay together.
System 1 holds the tool `owner_name(name)` (`OwnerTools`, `brain/owner_tools.py`, served through
`Brain`'s `extra` hook by `MindBuilder`), which records the name through `OwnerName.learn`;
`responder.md` tells System 1 to call it when the owner gives his name or what to call him. The
reply states that the name holds from the next session, since prompts read the label when a
session opens.

**Why:** `OwnerName.label` is the one source of the owner's name for prompts and records, and the
transcript names the owner by role.

## D-504 System 1 holds every default Claude Code tool under `auto`

**Status:** accepted, 2026-11-26.

**Decision:** under `claude.permissions: auto`, `ClientFactory` opens System 1's session with
`tools={"type": "preset", "preset": "claude_code"}` (`--tools default`) beside its MCP servers.
`disallowed_tools` holds `Agent`, `TaskOutput`, `TaskStop`, `KillShell` and `BashOutput`, which
Jarvis's own agents replace, and, without write folders, `Write`, `Edit`, `Bash` and
`NotebookEdit`. `allowed_tools` holds `Read`, `Glob`, `Grep`, `ToolSearch`, `Skill` and the MCP
names; the permission classifier judges every other call, `FolderPolicyHook` bounds the file
tools and the deny settings apply. `safe` mode and every other role keep their listed tools.
`ResponderSession` passes the read tools alone as `tools`.

**Why:** System 1 reaches `WebFetch`, `SendMessage`, `Bash` and the rest of the default set
without a per-tool list in code.

## D-505 Jarvis's agents are Claude Code sessions Jarvis opens and holds

**Status:** accepted, 2026-11-26.

**Decision:** the component `src/jarvis/agents/` (`Agents`) opens one Claude Code session per
agent as role `agent` through `ClaudeGateway`, on the model and effort `agent_start` names, in
Jarvis's root, with the system prompt `config/prompts/agent.md` (which includes
`decision_making.md`), the Facts and Standing preferences sections of `data/memory/MEMORY.md`,
the owner's skills listing and the brief. The session persists its transcript (`resume` reopens
it under its own id), holds the Claude Code default tools at `permission_mode="auto"` (the write
tools when `ClientFactory` receives write roots), the owner's plugins, and the `jarvis` server:
the Mac tools without the names in `SEND_TOOLS`, plus `escalate`. A `PreToolUse` hook
(`ToolFence`, `fenced_tools`) denies the `SEND_TOOLS` names under every server. The agents'
records (id, name, task, model, effort, status, session id, timestamps, conversation id, report,
questions, error) live in `data/agents/agents.json`, written at every change; a reload brings
live agents back `stopped`, and `Agents.resume` reopens them from their session ids. Entries live
in memory and are rebuilt from the session's jsonl (`get_session_messages`) when a view opens.
`Agents` publishes `AgentChanged`, `AgentFinished` and `AgentAsked`; each `Agent` publishes
`AgentOutput`. `escalate(question, blocking, default)` records the question; a blocking call
waits on a future that `agent_answer` resolves and `stop`, `delete` and `close` resolve with
"The task was stopped"; an answer that finds no waiter reaches the agent as a message from
Jarvis, which reopens a stopped agent. At most `agents.max_running` agents start or run at once.
System 1's tools are `agent_start`, `agent_list`, `agent_read`, `agent_message`, `agent_answer`,
`agent_interrupt`, `agent_stop`, `agent_resume` and `agent_delete`.

**Why:** an agent's reports, questions and conversation live in Jarvis's process and on disk, so
they outlast System 1's rewinds, handovers and reloads; decisions sit with whoever holds the
knowledge. Measured on this machine (2026-11-26): one agent process holds about 210 MiB resident
(logged at each open).

## D-506 System 1 holds Jarvis's agents in place of the CLI `Agent` tool

**Status:** accepted, 2026-11-26.

**Decision:** System 1's session holds the nine `agent_*` tools and no `Agent` tool; the
`SubagentFinished` event, the aside handling of subagent turns in `Responder` and
`ResponderSession`, and the rewind's background condition are removed. `AgentFinished` and
`AgentAsked` become `agent` proposals in the proposal queue (injection kind `agent`, signal line
`[Agent <name>]`, expiry one day) and reach System 1 through `inject()`. `Agents.unsettled()`
returns the stored reports and open questions of agents active in the last seven days, and the app
publishes them at start; the delivery ledger refuses the ones System 1 already received. An agent
whose query ended closes its process and holds status `idle`; `agent_message` or `resume` reopens
it from its session id (D-505, decision 23). `Agents` receives the brain's write roots, so an
agent writes in Jarvis's root under `claude.permissions: auto` and reads only under `safe`.
`MindActivity.agents` carries the running agent count.

**Why:** an agent's report and questions live in Jarvis's process and on disk, so a rewind, a
handover, a reload or a restart leaves them waiting for System 1.

## D-507 Agents are research helpers

**Status:** accepted, 2026-11-26. Amends D-505 and D-506.

**Decision:** an agent finds, reads, runs and reports; `agent.md` states that its work leaves
every file as it found it. Every agent runs on `agents.model` (Sonnet) at `agents.effort`
(medium); `agent_start` takes `task` and `name`. `agents.max_running` is 2. The session's
built-in tools are Read, Glob, Grep, WebSearch, WebFetch, Bash, Skill and ToolSearch; `Write`,
`Edit`, `NotebookEdit`, `Agent`, `Task` and the background-task tools are disallowed, so an agent
starts no subagents and `AgentView` draws no nested entries (`AgentEntry.parent` is gone). The
`jarvis` server holds the tools in `JARVIS_TOOLS` (`agent_opener.py`: Safari browsing and
reading, Mail, Calendar, Reminders, Books and WhatsApp chat lookups) and `escalate`; the
`SEND_TOOLS` fence stays. `Agents` receives no write roots under any `claude.permissions`
setting. System 1 does small changes itself and sends larger builds to the owner's Claude Code
sessions through the session tools. Stored records with the earlier fields load.

**Why:** collaboration keeps the owner in control of changes; a future Jarvis CLI carries workers
with tunable effort. Two agents at a time hold the process memory (about 210 MiB each) small.

## D-508 System 1 keeps one session transcript on disk

**Status:** accepted, 2026-11-26. Amends D-492.

**Decision:** each `ResponderSession` takes a UUID at construction and opens its CLI process with
`--session-id` (a fork under `--fork-session` carries its own), so its transcript is
`<config dir>/projects/<sanitized cwd>/<session id>.jsonl`. `SessionFiles` (`sdk/session_files.py`)
deletes a session's file and sibling folder by id inside the project folder of System 1's own
cwd, and logs one INFO line per deletion. `ResponderSession.discard()` closes the session and
deletes its transcript. The transcript goes when a fork switch retires the old session, when a
fork is discarded, when the 500k handover replaces a session (after the summary pass) or a failed
attempt closes its candidate, when a conversation end rotates the session, and after a usage-limit
drop. `Responder.start` clears every transcript in the project folder before the first session
opens. `Responder.close` closes the live session and keeps its transcript; the app deletes it
through `delete_transcripts()` after the conversation end has run the handover summary and the
memory pass. `Agents.delete` deletes the deleted agent's transcript by its session id in the
agents' project folder; a stopped or idle agent keeps its transcript for `resume`. The turn log
and memory hold what lasts; the summary pass, the memory pass and the start catch-up read turn
lines and open fresh sessions, and nothing else reads System 1's transcripts.

## D-509 Round 13 verification fixes

**Status:** accepted, 2026-11-26. Amends D-501, D-502, D-504, D-505, D-506, D-507 and D-508.

**Decision:**
- An agent session opens with replay. `Agent` owes the prompts it sent while a turn runs until
  their echoes arrive (the `SdkSession.append` rule, `holds`); a turn's result with nothing owed
  ends the turn, the process closes and the status is `idle`. A message sent while the agent
  starts waits for the open and then goes in. (D-505)
- `Agents.snapshot()` and `agent_list` return every agent not deleted, newest first. (D-505)
- `safari_js` leaves `JARVIS_TOOLS`. (D-507)
- `config/prompts/responder.md` states that a reload stops working agents, which resume with
  `agent_resume`, and that handovers leave them running. `Agents.load()` records each agent it
  sets from live to `stopped`; `unsettled()` returns an `AgentStopped` event for each, which
  `ProposalQueue.from_agent_stopped` turns into an `[Agent <name>]` line under the source ref
  `agent-stopped@<id>:<stopped_ts>`; the delivery ledger refuses a repeat. (D-505)
- The transcript line of a relaunch reads "resumes" and of a first start "starts". The sender tag
  of `AgentHistory` reads the configured assistant name. (D-505)
- A retired System 1 session's transcript stays until a query starts on a session whose `point`
  names its own session id (`ResponderSession.owns_point`); a second rewind after a fork switch
  finds its anchor. (D-508)
- Every session sets `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`; `CLI_TASK_TOOLS` (`Agent`,
  `TaskOutput`, `TaskStop`, `KillShell`, `BashOutput`, `Monitor`, `ScheduleWakeup`,
  `CronCreate`, `CronDelete`, `CronList`) lists the tools disallowed where the session runs in
  auto mode. `SdkSession.aside()`, `TaskEnded` and `InjectedReply` leave. (D-504, D-506)
- `Responder._hand_over_floor` sends the queued pieces before the sentence count resets.
  (D-501)
- Each transcription start while Input Monitoring is missing sends the helper
  `{"tap": "request"}`; the helper rechecks the grant and recreates the tap once it exists. The
  system prompt shows once under macOS's rules. (D-502)

## D-510 The memory pass edits, runs on Haiku and skips reloads

**Status:** accepted, 2026-11-27. Amends D-498 and D-499.

**Decision:**
- A reload carries its state across the restart. `HandoverState.point` holds System 1's latest
  transcript point, `Responder.snapshot()` keeps it after `close()`, and the restarted
  responder opens its session with that point as the rewind, keeping the transcript until the
  conversation ends and deleting every other transcript of its working folder
  (`SessionFiles.clear(keep)`). `AppLifecycle._end_conversation` runs no `delete_transcripts()`
  on a reload, `Brain.close(reloading)` runs no memory pass at a reload, and `Brain.start` runs
  no catch-up after `Brain.restore`. A start without a restored state is a normal start: the
  catch-up runs in the background and the start never waits for it. `memory_file.start_timeout_s`
  leaves; `memory_file.shutdown_timeout_s` is 300, a guard against a hung connection (a full
  pass over 100 turns takes about 104 s).
- The `memory` role runs Haiku at medium effort. The pass's system prompt, written to
  `<run_dir>/memory/system_prompt.md`, holds the whole text of the owner's `landau-thinking` and
  `skill-template` skills, read from `memory_file.skills_dir`, ahead of `memory_pass.md`.
- The reply holds one `=== <path>` block per changed file. A block of operations edits
  `MEMORY.md` or an existing skill: `--- replace` (exact old text, a line `+++`, new text),
  `--- append ## <Heading>`, `--- delete` and `--- section ## <Heading>`. A block of plain text
  is a whole file, as a new skill is. `MemoryEdits` (`memory/memory_edits.py`) parses and
  applies the operations to the current text; each applies exactly once or is skipped with an
  INFO line naming it. A file the edits leave unchanged drops out of the write. Owner-skill
  protection, `instructed:`, summaries and one git commit per skill stand.
- `memory_file.max_chars` is a guard of 160000 characters (about 40k tokens). A result over the
  guard, or a Recent section over `RECENT_LINES`, is refused with a WARNING and its turns wait
  for the next run. The shorten requests and `SHORTEN_TRIES` leave the pass; `MemorySeed` keeps
  its one shorten request.

**Why:** a reload keeps the conversation going, so its turns and System 1's session continue
into the next run; Haiku with the owner's method skills reads the whole memory at a low cost per
run, and edits keep each run's output short.

## D-511 Agents as GPU cores, `show_app`

**Status:** accepted, 2026-11-27. Amends D-505 and D-507.

**Decision:**
- `agents.max_running` is 16, a guard against runaway parallelism; the responder prompt states no
  count.
- `BrainState.running_agents` lists the agents starting or running in start order, kept by
  `BrainReducer` from `AgentChanged`. The GPU block of the brain view lights one tile per running
  agent, Core 1, Core 2 and on, while the agent runs; its caption names the lit cores. The
  transcript and the agent strip show the agents' short names.
- `show_app(app)` (`mac/app_front.py`, `mac/app_front_tools.py`) brings forward the window Jarvis
  worked in: Safari raises Jarvis's own window (`SafariApp.raise_own`) and activates Safari,
  Terminal raises the window `TerminalApp` last opened or entered a line in, and Calendar,
  Reminders, Mail, WhatsApp, Pages, Keynote, Numbers, Books, Music and Notes activate with their
  front window. The tool is read-only, joins the Mac tools whenever a driven app is on and serves
  the in-process server and the stdio server alike. `JARVIS_TOOLS` is unchanged.

## D-512 The prompt tree, the resume seed and the free Recent section

**Status:** accepted, 2026-11-27. Amends D-510.

**Decision:**
- Every text a model reads states each piece of information once, in the file whose
  responsibility it is. Shared files sit high in a tree and role prompts pull them in with
  `{include: <name>}`: `jarvis.md` (who Jarvis and the owner are, and Jarvis's parts: System 1,
  the agents, the memory pass) for every role; `paradigm.md` (the line grammar and the signal
  tags, `PARADIGM.md` renamed) for System 1 and the handover summary; `decision_making.md` for
  System 1 and the agents; `memory_shape.md` (the memory file's sections and their rules) for
  the memory pass and the memory seed. The paradigm header and its common and mind parts leave
  `PromptLibrary`; the mind part lives in `responder.md`.
- A prompt speaks to its reader's own task, in its own terms. A tool description says what the
  tool does and, for the Mac tools served to other sessions through `mac_mcp`, when it is called;
  `responder.md` names a tool where the conversation shapes its use (silence, speech, the
  read-back of a send) and keeps one line naming the domains its tools cover, so tool search
  finds the deferred `jarvis` tools. The send tools keep "only after the owner has explicitly
  asked" in their descriptions; `responder.md` keeps the read-back conversation. Data lines carry
  facts: the `[Agent]` line of an agent stopped by a restart names the task alone.
- The memory pass's system prompt holds `memory_pass.md` followed by the owner's
  `landau-thinking` and `skill-template` skills. Its prompt states where each finding goes (the
  memory file's sections, the lexicon, the skills, the owner's own skills), that new lines go to
  the end of their section, that lines sharing one principle merge, and that the file stays
  concise; the message names no character figure. `memory_shape.md` carries Recent's fifteen
  lines. `MemoryFolder` checks the character guard and the section order alone, so a long Recent
  section is written.
- `SessionPrompt` keeps the summary and the carried lines its prompt holds, `HandoverState`
  carries them as `seed_summary` and `seed_lines`, and a session resumed at a reload opens with
  that seed, so the resumed transcript and its prompt hold each line once.
- The memory file's corrections section is `## Mistakes`: corrections outside every skill, which
  merge into a standing preference when they share a cause. `MemoryFolder.memory` reads the
  heading `## Corrections waiting for a skill` of an older file as `## Mistakes`.

**Why:** one place per fact keeps the prompts consistent as they change, and every pass that
writes a valid file moves on to the next turns.

## D-513 The memory pass runs on Sonnet

**Status:** accepted, 2026-11-27. Amends D-510.

**Decision:** the `memory` role runs Sonnet at medium effort (`claude.roles.memory: sonnet`).

**Why:** on the same input, Haiku invented a correction in one of three passes and pasted a task
result into a skill in another; Sonnet with three prompt lines gave the same clean result twice.

## D-514 Agents hold cores; the Tasks page shows them as cards

**Status:** accepted, 2026-11-27. Amends D-505 and D-507.

**Decision:**
- The screen has a third view, Tasks (`VIEWS = ["brain", "transcript", "tasks"]`, Ctrl-G). The
  agent strip leaves the Transcript. Tasks draws the agents with a core as cards (two columns from
  100 cells, one below) and the recent agents as clickable picker rows under them; an opened agent fills the page.
  Cards read their live line from `AgentOutput` (`AgentSummaries`), without a model call.
- `agents.max_running` (16) is the number of cores. `Agents` gives an agent the lowest free core
  at its start (`AgentRecord.core`, persisted); the agent keeps it while it runs and for
  `agents.keep_s` seconds (600) after it finishes, then it is recent (`core` None) and the core
  is free. With every core held, a start moves the finished agent idle longest to recent and
  takes its core; with every core running, the start is refused. `resume`, `message` to an idle
  agent and `answer` give a recent agent the lowest free core. The expiry runs inside `snapshot`
  and at every start and resume.
- `AgentChanged` carries `core`. Every UI-facing name of an agent is `Core N` (cards, agent view,
  tool blocks, brain captions); a recent agent shows its name. The Brain's GPU lights the tile of
  each running agent's core number.
- The Transcript keeps no agent lines. An agent shows as its `agent_start` block, headed with its
  core, whose result changes to `Core N finished`, `asks`, `stopped` or `failed`; other agent tool
  blocks name the core in their header.
- Every agent tool takes `Core N`, `N`, the name or the id. `agent_start` returns
  `Core N (id <id>) runs: <name>`; `agent_list` shows `Core N · name · status · task` for
  agents with a core and `recent · name · finished <time> ago` for recent ones.

- The Tasks page has no buttons: a click on a card or row opens the agent, keys act on the selection, one hint line names them. The agent view draws the agent's text as markdown with LaTeX formulas as Unicode (`unicodeit`, which gave `mc²`, `∑ᵢ₌₁ᴺ xᵢ`, `ℏ²`; `pylatexenc` left `^`/`_` markers; `\frac` and `\sqrt` are rewritten first).

**Why:** a core number names an agent in the way the Brain already draws it, and the keep time
bounds the cards on screen while a finished agent stays resumable from Recent.

## D-515 Every System 1 tool call records its action

**Status:** accepted, 2026-11-27. Amends D-514.

**Decision:** `ResponderSession` pairs each built-in tool call in the stream (WebSearch, WebFetch,
Bash, Read, Glob, Grep, Skill, ToolSearch, Write, Edit, NotebookEdit; the calls of System 1
itself, `agent` None) with its `ToolOutcome` by `tool_use_id` and passes name, input and result to
`Responder.record_action`. The `mcp__jarvis__` tools keep recording through the `JarvisTools`
callback, so their results read as before. `record_action` flattens and bounds every result alike.

## D-516 A message resumes an agent; selecting and opening are separate; agents work in the run folder

**Status:** accepted, 2026-11-27. Amends D-514.

**Decision:**
- `Agents.message` wakes an agent that is idle, stopped, failed or recent with the message. The
  agent takes the lowest free core; while every core runs an agent the message is kept, the record
  shows `waiting` (`waiting for a core` on its row) and the agent wakes when a core frees. The
  `resume` method, the `agent_resume` tool, the `r` key, Ctrl-E and the `Continue.` default are
  gone. The owner's typing in an agent view takes the same path. The proposal for an agent a
  restart stopped says a message continues it.
- A click selects a card or a Recent row; a double-click or Enter opens it. Ctrl-X, Ctrl-K and
  Delete (one confirmation press) act on the selection, Recent rows included. The status-column
  click on a row folds it.
- Agents run in `data/run/agents`, so their session files sit in that folder's project. The root
  `paths.wiki_dir` is an added directory and the folder-policy hook's read root. `AgentFolders`
  returns the legacy folder `paths.wiki_dir` for a session whose transcript sits only there;
  `AgentOpener`, `AgentHistory` and `delete` follow it.

**Why:** a message is the one act that continues an agent; the owner's `claude --resume` lists for
his home folder hold his own sessions only; a click that selects leaves the owner free to act on
an agent without leaving the table.

## D-517 The redesigned views; agents carry a title

**Status:** accepted, 2026-11-27. Amends D-514 and D-516.

**Decision:**
- The Brain, Transcript and Tasks views share one visual language: stepped margins, labelled turns
  in `TurnBlock`, tool lines with status marks (`tool_frame`), `terminal_text.clean` on every tool
  text, a status bar that counts `working N` and `asks N`.
- Tasks: a `TaskCard` is one slot tall (Ctrl-O doubles it) with `Core N · title` and the status on
  its top edge; the cards of odd cores fill the left column and those of even cores the right one
  from 120 cells; Recent is an inbox grouped by day with the status mark, title, finish time and
  gist. A click selects, a double-click or Enter opens, Ctrl-O expands, Ctrl-X, Ctrl-K and Delete
  act on the selection. The agent view carries `Now` and `Brief` blocks under the header.
- `agent_start` takes `title`, a few words in the owner's terms on what the agent is for.
  `AgentRecord.title` stores it and `AgentRecord.heading` returns it, or the humanised name for a
  record stored without one. Cards, Recent items, the agent view header, the transcript's
  `agent_start` line, the `agent_start` reply and `agent_list` show the heading; `name` stays the
  agent's unique handle for the agent tools.
- A turn of an agent that opens with tool calls shows its first tool line on the label's row.

**Why:** the owner approved the redesign renders; a title in the owner's terms reads faster than a
slug, and `name` keeps addressing stable.


## D-518 Selection copies to the clipboard; interruptions draw as a line

**Status:** accepted, 2026-11-27. Amends D-517.

**Decision:**
- A mouse selection in any view is copied to the macOS clipboard through `Clipboard` at
  `TextSelected` (`SelectionCopier`) and the status bar shows `copied` for a second. In the
  Transcript and the agent view the copy holds the logical text of the selected rows (`RowTexts`):
  wrapped lines join with single spaces, real breaks stay, labels, times and margins are left out.
- `AgentHistory` turns Claude Code's `[Request interrupted by user…]` messages into entries of kind
  `interrupted`; the agent view draws them as the dim line `✕ interrupted` without a speaker.
- Every hint line reads `ctrl+o fold/unfold`; a click on the Brief block folds it alone.
- The text column of the Transcript and the agent view holds up to 160 cells; the tab underline
  moves in 0.15 s (`SnapTabs`).
- UI tests wait on events and conditions (`until`, `relayout`, `wait_for_animation`).

**Why:** Terminal.app ignores OSC 52, so Textual's own copy never reaches the clipboard.


## D-519 Transcription defers the full stop; no Accessibility text writes

**Status:** accepted, 2026-11-27. Amends D-490, D-502. Superseded by D-536, 2026-11-29.

**Decision:**
- Parakeet ends each piece at a pause with a full stop. `Transcription` writes a piece that ends
  in exactly one full stop (`ends_in_stop`: "?", "!", "...", known abbreviations and decimals stay
  as written) without it and holds the stop. The next piece writes it: after a single space where
  that piece starts with a lowercase letter, in front of a space everywhere else. Where the mode
  ends (the key, the owner's name, any disable) a held stop is dropped and nothing is typed at the
  cursor. A collection follows the same rule inside its text. A piece
  that stays as written goes in with one trailing space.
- `Transcription._joined`, `TextTyper.replace`, the `AXSelectedText` writes, `TextField.replaces`,
  the session per field and the `OwnerTyped` / `FieldFocused` bookkeeping in `Transcription` are
  removed; the selection collapse to the end before an insert stays.
- Queued pieces that System 1 receives as one batch join through `batch_heard`: a piece ending in
  one full stop followed by a piece starting with a lowercase letter drops the stop. Pieces
  already sent stay as they are.
- The key tap leaves: `KeyTap`, its request path, the Input Monitoring access request and log
  lines, `OwnerTyped`, `FieldFocused` and the `OWN_EVENT` mark on posted events are removed; the
  Carbon global hot keys stay and no Input Monitoring grant is needed.
- `sentence_count.py` lives in `audio/` and serves `Transcription` and the responder.

**Why:** the field receives each word once, in order, and a sentence the transcriber split at a
pause reads as one sentence in every app, with Accessibility used for reading and the caret only.

## D-520 A bundled plugin and one `jarvis init` for new installs and upgrades

**Status:** accepted, 2026-11-27. Extends `skills.owner_plugin_dir`.

**Decision:**
- `plugin/` in the repository root is a local Claude Code plugin named `jarvis`
  (`.claude-plugin/plugin.json`) with copies of `landau-thinking` and `skill-template`. Every
  session that gets plugins (System 1, agents) loads it, then the owner's optional
  `skills.owner_plugin_dir`. The "Your skills" listing names each skill `<plugin>:<skill>`, the
  plugin name being the manifest's `name` or the folder name.
- The memory pass reads `landau-thinking` and `skill-template` from the bundled plugin and writes
  learned skills to `memory_file.skills_dir` (default `~/.claude/skills`), created when missing.
- `jarvis init` is the first-install and upgrade path and a second run changes nothing: folders
  (`data/`, `backups/`, `memory/`, the skills folder), a once-only backup of the earlier database
  (sqlite backup API) and memory files to `data/backups/pre-lean-<stamp>/`, the stored owner's name
  kept, `core.md`, `MEMORY.md` seeded from the old database while it is absent, then checks of the
  models, the bundled plugin and the macOS permissions readable without a prompt (Accessibility,
  Screen Recording, Input Monitoring, Calendars, Reminders).
- A normal start whose folders, backup or seed step is pending prints one line naming
  `jarvis init`, then starts.
- `fetch-models` without names downloads `ModelFetcher.required()` (the defaults, plus `qwen` while
  `tts.engine` is `qwen`); `--list` prints each model's state, folder and repository and downloads
  nothing. The Pocket TTS weights fill the Hugging Face hub cache; the other models fill `models/`.

**Why:** a clone of `main` has to work for a new user and for an owner of an earlier Jarvis data folder
without the owner's own skills folder; the bundled copies carry the memory pass's two skills, and
the backup keeps the earlier data recoverable.

## D-521 A resumed session skips the warm-up

**Status:** accepted, 2026-11-27.

**Decision:**
- `responder.warm_at_start` sends the warm-up query when the first session is fresh; a session
  resumed from a restored point (D-510, D-512) is warm and receives none, so the warm-up never
  enters System 1's history after a reload.
- The rewind of a listening reply keeps the D-492 rules.

## D-522 One skills folder, the owner's plugin; init asks before touching CLAUDE.md

**Status:** accepted, 2026-11-27. Amends D-499 and D-520.

**Decision:**
- `memory_file.skills_dir` is removed. The memory pass writes learned skills, its `skills.json`
  ownership manifest and its git history into `<skills.owner_plugin_dir>/skills/`, the folder every
  session loads. `skills.owner_plugin_dir` defaults to `<paths.data_dir>/plugin`, so `--data-dir`
  moves it; an owner who points it at his own plugin root (a folder holding `skills/`) shares his
  skills with Jarvis. The committed `plugin/` stays Jarvis's built-in skills and the pass never
  writes there.
- `jarvis init` creates `data/plugin/skills/` and `.claude-plugin/plugin.json` named `owner` for the
  default location; a plugin root the owner set keeps its own files.
- Skills history turns on where the skills folder lies inside a git repository the owner already
  has (root at the skills folder, the plugin folder or above, and not ignored by it); every git
  command is limited to the paths under the skills folder. Jarvis creates no repository; without
  one, skills are written plainly and the log says history is off.
- `jarvis init` asks `May I add a short section to <path> so your Claude Code sessions know Jarvis
  can message them? [y/N]`. Yes adds the section once; no or an empty answer skips it. Without a
  terminal the step skips and prints `--claude-md-section`, the flag that adds the section without
  asking. A file that holds the section is reported without a question.

**Why:** one folder serves the owner's skills, the pass's writes and the sessions' loading, and
init changes a file outside the repository only with the owner's yes.

## D-523 System 1 and the agents hold the tools for work beside the owner

**Status:** accepted, 2026-11-28. Amends D-504 and D-507.

**Decision:** `ClientFactory` disallows `LONG_WORK_TOOLS` for the `responder` and `agent` roles in
both permission modes: Agent, Artifact, ArtifactComments, ArtifactData, Workflow, ReportFindings,
ListAgents, SendMessage, the background-task tools (TaskOutput, TaskStop, KillShell, BashOutput),
Monitor, ScheduleWakeup, CronCreate, CronDelete, CronList, PushNotification, RemoteTrigger,
EnterWorktree, ExitWorktree and DesignSync. `disallowed_tools` removes the tools the CLI adds on
its own, Artifact included, and the Artifact paragraph the CLI appends to the system prompt (CLI
2.1.319, measured through a local proxy, research/notes/r13_probe/). System 1 keeps Read, Glob,
Grep, Bash, Write, Edit, NotebookEdit, WebSearch, WebFetch, Skill, ToolSearch and slash commands
by mode as before. Agents receive the brain's write roots: under `claude.permissions: auto` an
agent holds Write, Edit and NotebookEdit inside Jarvis's root and deny list through the same
`FolderPolicyHook`; under `safe` it reads. The `SEND_TOOLS` fence stays. The owner's Claude Code
sessions keep their own setup; Jarvis reaches them through `SessionTools`.

**Why:** the owner is present and steers; work lands in his apps and files with him watching.
Tool definitions drop from about 55,000 to about 10,000 characters per request. The owner asked
for agents that write (2026-11-28).

## D-524 Chrome is ready when its extension is on the bridge

**Status:** accepted, 2026-11-28.

**Decision:** after a launch, `ChromeOpener.ready` waits for the native host's socket and then for
`ChromeBridge.listed`: the bundled CLI started as `--claude-in-chrome-mcp` answers
`list_connected_browsers`, and a listed browser with `isLocal` true makes Chrome ready, all within
`automation.chrome_ready_s`. The check makes no model call and the CLI holds the login; the
bridge's process carries `CLAUDE_CONFIG_DIR` from `claude.config_dir` when set. A Chrome already
running with a live socket is ready at once. The log line reads "Chrome ready in X s (socket A s,
bridge B s)". System 1's prompt has it call `list_connected_browsers` and retry once after a "not
connected" answer.

**Why:** on a cold start the socket appears before the extension registers on the bridge
(measured 2026-11-28), and the CLI's browser tools connect through the bridge.

## D-525 The prompt rework of round 13c

**Status:** accepted, 2026-11-28.

**Decision:** `core.md`, `responder.md` and `agent.md` are rewritten as reasoned prose around one
root: the owner's attention is the scarce thing. `core.md` speaks in the first person; `responder.md`
holds one rule per topic (hearing, acting while he speaks, doing the work, acting with care,
thinking, quick and long work, news from background work, later and elsewhere, speaking, a few
exchanges) with its reason; `agent.md` states how an agent works a task and where its results land.
The line `{tool_summary}` of `responder.md` carries the tool package's app lines
(`ContextAssembler`); the send policy and the `calendar_add` rule live in "Acting with care", and the
Chrome retry rule sits beside the tool search sentence. The tool summaries address System 1 as
"you" and the owner as "he". `MEMORY.md` holds what is particular to the owner. The memory pass
receives the brief (`core.md` and the rendered `responder.md`) under `# The brief`, checks each new
line against it, and lists a rule that holds for any owner as `brief: <rule>` in Proposed rules.
`Transcription._put` logs the exact typed text with `repr` at DEBUG.

**Why:** 24 owner corrections of 2026-11-25 to 2026-11-28 mapped to contradictions and duplicates
between the three prompt files and the memory file (plans/r13c_prompts/MAPPING.md). Turns logged
after 2026-11-28 are the new baseline for reading corrections; the owner's live memory file before
the rework is `data/memory/MEMORY.pre-r13c.md`.

## D-526 Jarvis's one-way tools reach the permission classifier

**Status:** accepted, 2026-11-28.

**Decision:** which Jarvis tools Claude Code's auto-mode classifier judges for System 1.

**Chosen option:** each tool set declares `JUDGED`, beside its `SUMMARY`; `MacTools.judged()`
and `SessionTools.JUDGED` make System 1's set, `JarvisTools.judged` lists it, and
`ClientFactory` leaves those names out of `allowed_tools` under `claude.permissions: auto`. Under
`safe` every Jarvis tool stays allowed. Agents keep their tools and the `SEND_TOOLS` fence. The
approval matrix:

| Act | Tools | Gate |
|---|---|---|
| Read, look, search; Jarvis's own state | every read tool, `mute`, `reload`, agents, intentions, `lexicon_correct`, `owner_name`, `off_record`, `transcribe`, `watch_session` | pre-approved |
| Bounded creates and edits, typing | adds, edits, marks, moves, playback, `type_text`, `copy_text`, `safari_fill`, `safari_upload`, `safari_open`, `safari_navigate`, iWork edits | pre-approved |
| Arbitrary code | `terminal_run`, `terminal_type`, `safari_js` | classifier |
| Mail, WhatsApp, Safari sends | `mail_send`, `mail_redirect`, `whatsapp_send`, `whatsapp_send_file`, `safari_submit`, `safari_click` | read-back with code, then classifier |
| Session messages | `message_session`, `interrupt_session` | classifier |
| Calls | `whatsapp_call` | classifier |
| Deletes | `mail_delete`, `mail_mailbox_delete`, `mail_draft_discard`, `mail_draft_delete`, `mail_settings`, `calendar_delete`, `calendar_remove`, `reminder_delete`, `reminders_list_delete`, `iwork_delete`, `music_playlist_delete`, `music_playlist_remove` | classifier, no read-back |

**Reason:** one-way acts reach the classifier, which reads the conversation and also stops a
model that replays a send's confirmation code without the owner's yes; reversible acts stay fast.
The read-back serves the sends whose words leave in the owner's name (mail, WhatsApp, Safari); a
delete the owner names runs at once. The classifier's handling of an MCP tool outside
`allowed_tools` was checked with the bundled CLI (cc_version 2.1.319) through a scripted local
proxy, no model call (research/notes/r13d_approval.md).

## D-527 Messages to the owner's Claude Code sessions go at once

**Status:** accepted, 2026-11-28.

**Decision:** how `message_session` and `interrupt_session` reach a session.

**Chosen option:** each call writes the message at once; the read-back, `OwnerTurn`,
`Confirmation`, `Responder.answering` and `sessions.approval_s` leave. `responder.md` states that
a session message goes at once and that a send runs on the owner's own words.

**Reason:** the owner's sessions are his own tools beside him; the classifier (D-526) judges each
message, and the prompt carries the rule of his words.

## D-528 Jarvis keeps what it makes in its workspace

**Status:** accepted, 2026-11-28.

**Decision:** where Jarvis's sessions write files of their own.

**Chosen option:** `<data_dir>/workspace/` (`PathsConfig.workspace_dir`), created at startup, is a
read root of System 1, the agents and the Mac tools in both modes and a write root under `auto`.
`WorkerPolicy.deny()` closes the rest of the data folder by one pattern pair per entry directly
inside it other than `workspace`, both spellings, read at each call; the settings file and
`FolderPolicyHook` take the same list. `Preflight.write_locations` lists the workspace folder.
Body facts say "I keep what I make in my workspace, ..." under `auto`.

**Reason:** Claude Code's deny rules win over allow rules and a `!` carve-out reaches no `//`
rule (permissions documentation, "Read and Edit"), so the open folder is expressed by denying its
siblings. The settings file holds the per-entry pairs and no rule for the bare data folder, which
the CLI reads as the folder and everything in it. Measured with the bundled CLI and the scripted
proxy (research/notes/r13d_approval.md): Read and a Bash write inside `workspace` pass; Read, `cat`
and a redirect into `memory` and `cat` of `jarvis.db` are denied; an entry created after the
settings file stays open to the CLI until the next session start.

## D-529 The echo canceller renews at the first reply after an audio slip

**Status:** accepted, 2026-11-28.

**Decision:** how the helper's AEC3 recovers when the audio clocks slip.

**Chosen option:** an input overflow or underflow, a DAC step or a late callback marks the
canceller stale and logs the stream's input and output latency (one INFO line per burst, and at
open). At the first played block of the next reply (non-zero playback after `GAP_S` of zeros)
with the mark set, `EchoReset` swaps in a spare canceller built off the callback, logs one INFO
line and builds the next spare; at most one swap per reply.

**Reason:** call apps slip the audio clocks (the echo lag moves from 150 ms to 170-177 ms) and
duck Jarvis's echo; the adapted canceller then removed 2 dB, a fresh one at the span start 33-36
dB in the first 0.65 s (dumps of 2026-11-28 17:23 and 18:52-18:53). A spare builds in 0.15 ms and
swaps in 0.1 us, so speech waits on nothing. The offline replay (research/notes/r13d_echo.md)
shows each swap on a span's first non-zero block and the swapped span at 33.4 dB; `GAP_S` lives
in `echo_reset.py` so the helper process imports no logging module.

## D-530 The occasional doubled ". " of transcription comes from the receiving box

**Status:** accepted, 2026-11-28. Follows D-525. D-536's single paste ends the doubled ". ".

**Decision:** whether Jarvis's transcription changes for the doubled full stop.

**Chosen option:** left as it is.

**Reason:** Jarvis's logged paste lengths sum to the message minus exactly those two characters, at
a paste that begins with ". " (5 occurrences, 1 of 9 such pastes in one message); the input box
that receives the paste doubles it.

## D-531 Pocket TTS heteronyms vary from run to run

**Status:** accepted, 2026-11-28.

**Decision:** whether Jarvis corrects heteronym readings of Pocket TTS.

**Chosen option:** left as it is.

**Reason:** Pocket TTS reads graphemes with no G2P and samples at temperature 0.3, so heteronyms
vary: "live today" read /laɪv/ in 22 of 24 runs and /lɪv/ in 2; "We live in Munich" /lɪv/ in 12
of 12.

## D-532 The Spotify state script names its locals apart from Spotify's dictionary

**Status:** accepted, 2026-11-29.

**Decision:** how the now-playing script of Spotify names its variables.

**Chosen option:** every variable `STATE_SPOTIFY` assigns is an identifier free in Spotify's
scripting dictionary; the artwork address is `artworkUrl`. A test pins the assigned names
against the dictionary's single-word terms.

**Reason:** inside `tell application "Spotify"` a name of the dictionary resolves to Spotify's
property, and assigning to `artwork` raised -10006 after `spotify_play` had started playback.

## D-533 The conversation lasts as long as System 1's session

**Status:** accepted, 2026-11-29. Supersedes D-007; amends D-081, D-162 and D-508.

**Decision:** when a conversation ends.

**Chosen option:** System 1's session and the conversation live from the first touch of a run
until shutdown or the 500k handover. `Responder` publishes `SessionHandedOver` as each handover
swaps in its session, and `ConversationClock.run` ends the conversation there; shutdown ends it
through `clock.end()`; the next touch opens the next conversation. The responder keeps its
session across every conversation boundary and reads `ConversationStarted` and
`ConversationEnded` for the conversation id alone. Off the record lasts until the owner switches
back or the conversation ends at shutdown or a handover. A reload restores the conversation
whenever the reload file is at most an hour old (`reload_store.MAX_AGE_S`).

**Reason:** the summary carry-over D-007 relied on is gone, and the 500k handover bounds the
session's history; Denis's decision of 2026-11-29.

## D-534 Tool rows appear as System 1 calls the tool

**Status:** accepted, 2026-11-29.

**Decision:** when the transcript shows System 1's tool calls.

**Chosen option:** `ResponderSession` hands each main-thread `ToolCall` to `on_call` and each
`ToolOutcome` to `on_outcome`, cut or not, and closes a call still open at the stream's end as
`Interrupted`. `Responder` publishes `ToolCalled` (call id, name, JSON arguments) and
`ToolAnswered` (call id, result text, failed). `JarvisTui` draws a row with `●` at the call and
completes it with `✓` or `✕` at the answer; `ExchangeRecorded` keeps its `[Action]` lines and
the transcript draws from the two tool events alone. A `jarvis` tool whose handler raises
answers with `is_error`.

**Reason:** Denis's decision of 2026-11-29: the transcript follows the work as it happens.

## D-535 One `jarvis` command starts the clone from any folder

**Status:** accepted, 2026-11-29.

**Decision:** how the owner starts Jarvis without changing into the repository.

**Chosen option:** `jarvis install-command [--path FILE]` writes `~/.local/bin/jarvis` (the
default path), a shell script marked as the launcher that runs
`exec uv run --project <repository> jarvis "$@"`. Every start uses the clone's `.venv`,
configuration and `data/`, which Jarvis finds from its own file location, and relative arguments
such as `--config ./x.yaml` keep meaning the folder the owner typed in. A later run replaces an
earlier launcher; a file without the launcher's marker stays untouched and the command exits 1.

**Reason:** Denis's decision of 2026-11-29: `jarvis` works from any folder. A launcher script keeps
every package inside the project's `.venv`, the one place packages are installed.

## D-536 Transcription records and pastes once

**Status:** accepted, 2026-11-29; supersedes D-519.

**Decision:** how transcription turns speech into text at the cursor.

**Chosen option:** transcription is off until `ui.global_keys` binds `transcribe`; the shipped
configuration binds no key. The first press closes the listening gate and starts a `Dictation`:
`SpeechInput` sends every block that passes the half-duplex gate to it, and it streams the audio
to Parakeet. In each partial, the words up to the last `.`, `?` or `!` that another word follows
are the settled part; when it reads the same in `STABLE_PARTIALS` (2) partials in a row and ends
within the stream's timed span, its lexicon-corrected text is committed, the audio up to that
word's end is dropped and the stream starts again there. A comma commits nothing. When the audio since the last commit nears the timed span (2 s
below it), the recording cuts at the quietest stretch, queues a batch pass over the audio before it and
restarts the stream. The next press
runs one batch pass over the audio the commits left, joins the committed text and that pass's text
with single spaces, puts the whole text on the clipboard and presses Command-V once through
`TextTyper.paste`, whatever holds the focus; the text stays on the clipboard. The per-piece
pasting, the held full stop, the clipboard collection and `listen.transcribe_collect_s`, the
focus and selection checks, System 1's `transcribe` tool and the end of the mode by the owner's
name are gone. A `TranscriptionBadge` helper process shows the recording: a dark 44 x 22 point
pill with three brass dots that stretch with the microphone level, a light that runs across them
during the last pass and a settle at the paste; a non-activating panel on every Space, visible
only while a recording runs, dragged anywhere inside a screen's visible frame and remembered in
`data/badge.json`.

**Reason:** Denis's decision of 2026-11-29, after OpenWhispr: dictation without a model behind it
reads best as one paste of the finished text, and most people already run a dictation app, so
the mode is opt-in. Measured on five synthetic multi-sentence clips (`research/notes/
r13_transcription_v2.md`), two identical partials commit as early as one and leave 5 of 22
sentences for the final pass, against 10 at three. One paste of the whole text also ends the
doubled `. ` of D-530, which appeared at the boundary between two pastes.


## D-537 An armed session reports the reply to Jarvis's message

**Status:** accepted, 2026-11-30.

**Decision:** how the session watcher finds the reply to a message Jarvis sent.

**Chosen option:** `SessionTranscript.jarvis_turn` returns the turn whose start line, or an
attachment inside it, is the last message Jarvis sent, wherever turns that peers, task
notifications or the owner started after it put it, with its report, its report id, whether it
holds its `turn_duration` entry and whether a turn the owner typed followed. `SessionWatcher`
publishes that turn's report once it has ended (its `turn_duration` entry or the idle flip) and
its report id differs from the reply on record at `arm`. `watch` reports the reply to Jarvis's
last message when no turn the owner typed followed it. An armed session that leaves the watch
with no new report logs one INFO line.

**Why:** on 2026-11-30 a session's turn holding Jarvis's message ended at 19:32:43, a background
agent's message opened a new turn 23 ms later, and the watcher, which read only the newest turn,
dropped the session at its idle flip without publishing; Jarvis learned of the reply only by asking.

## D-538 terminal_run opens its tab in the background

**Status:** accepted, 2026-11-30.

**Decision:** whether opening a Terminal tab brings Terminal forward.

**Chosen option:** `TerminalApp.open` runs `do script` without `activate` and reads the id of the
window that holds the tab `do script` returns. The app in front keeps the focus; on a Mac set to
prefer tabs the tab joins the front Terminal window. `show_app` brings Terminal forward when the
owner asks.

**Why:** Terminal's scripting creates no tab (`make new tab` fails with "AppleEvent handler
failed", measured 2026-11-30), and `do script` without `activate` left Finder in front while the
new tab opened (measured with Finder in front).

## D-539 A muted Jarvis wakes when the address classifier judges the sentence speaks to him

**Status:** accepted, 2026-11-30. Supersedes D-068 for the muted gate. Amended by D-542.

**Decision:** how a muted Jarvis judges a sentence that holds his name.

**Chosen option:** with `listen.wake_model: classifier` and models/address_classifier.npz present,
`NameGate` hands the words in view, each name window replaced by `[NAME]` with its trailing
punctuation, to `AddressClassifier`: a logistic head on nomic-embed-text vectors
(`classification: ` prefix) trained by tools/train_address_classifier.py on 600 generated
sentences over 20 names and 338 labelled log sentences. A probability of at least
`listen.wake_threshold` (0.5) wakes him. Without the weights, or with `wake_model: comma`, the
punctuation rule of D-068 judges. Interrupting Jarvis while he speaks is unchanged.

**Why:** a comma from Parakeet appears where the owner is not speaking to Jarvis, and goes missing
where he is. On the owner's logged sentences (grouped two-fold split) the comma rule reached
precision 0.70 and recall 0.75, the classifier 0.89 and 0.89, at 15.6 ms per sentence
(research/notes/name_classifier.md).

## D-540 Drafts grow to a unit of three sentences, then anchor

**Status:** accepted, 2026-11-30. Supersedes D-481; amends D-492 and D-501.

**Decision:** every submission of the owner's words carries `Reply.tail`, the sentences since the
anchor its query holds; the anchor is the end of the last kept submission's turn. A submission
whose tail is under `turns.unit_sentences` (3) is a draft: the next piece cuts it if it runs,
takes the fork rewound to the anchor and repeats the draft's text ahead of its own words; a
finished `<|nothing|>` draft rewinds too, a draft that ran a tool call stays. A submission at three
or more is kept and never rewound. While a kept run is going, pieces queue unseen with pending
futures, counted on their joined text: a whole unit joins the run at a tool call
(`ResponderSession.append`); the run's first text cuts it and the queue goes as one piece framed by
`[Listening]`; the run's end, `turns.queue_sentences` (6) queued sentences, the playback and the
commit send the queue. A piece after a finished kept run, or over a reply that played, goes at
once. `paradigm.md` defines `[Listening]` as the owner having kept talking while what System 1
started to say stayed unspoken. Speech still plays only from the commit.

**Why:** pieces queued against a finished reply waited for the bound or the commit (log
2026-11-30 16:30-16:31: up to 32 s after a `<|nothing|>` reply), and a queued piece resolved with an
older reply's outcome; drafts give a ready reply at every pause, anchors keep three sentences of
owner context out of the rewind, and the queue keeps System 1 silent while words wait.

## D-541 One tool sends, one tool watches

**Status:** accepted, 2026-11-30. Supersedes the arming of D-537 and of D-527.

**Decision:** how Jarvis sends to a Claude Code session and how it learns of a reply.

**Chosen option:** `message_session` and `interrupt_session` write the message and arm nothing.
`watch_session(session_id, until)` starts the session's one watch; a new watch replaces the
earlier one (mode and baseline), logs one INFO line, and a watch fires once and ends. `until` is
`reply` or `idle`. `reply` publishes when the transcript's latest report id differs from the id on
record at the watch's start and holds text, whether the session is busy (stage `reply`) or idle
(stage `both`). `idle` publishes the latest turn's final report (stage `both`) at the session's busy
to idle flip, and at once when the session is idle at the call. A closed session ends its watch
with a `done` notice. `responder.md` states that sending and watching are separate and that the
owner's preference picks the mode. `SessionTranscript` keeps `final_report` and `final_report_id`;
`jarvis_turn`, `holds_jarvis_message`, `turn_ended`, `JarvisTurn`, `arm_open_turns` and
`sessions.idle_grace_s` leave.

**Reason:** one tool does one job; the owner decides per request whether a session's next reply or
its completion is the news.

## D-542 The address classifier ships in the repository and is the only judge of an addressing name

**Status:** accepted, 2026-11-30. Amends D-539; supersedes D-068 for the muted wake and for typed
lines.

**Decision:** how Jarvis judges a sentence that holds his name, and which paths ask.

**Chosen option:** `AddressClassifier` is a logistic head (C=16, balanced classes) over the
nomic-embed-text vector (`classification: ` prefix) of the sentence's window, up to 12 words
before the first `[NAME]` and 8 after the last, joined with six punctuation indicators around
`[NAME]` (comma or sentence mark after it, sentence mark or text start before it, comma before it,
text end after it, text start before it). Its weights, `src/jarvis/audio/address_classifier.npz`
(774 coefficients and an intercept, no training text), ship in the repository and always load;
tools/train_address_classifier.py writes them. A probability of at least `listen.wake_threshold`
(0.5) counts as addressed. `NameGate` asks it for every muted name and for every typed line
during a reply (`TurnController._submit_text`). The punctuation rule, `listen.wake`,
`listen.wake_model` and the fallback without weights leave; the weights load from the source tree
alone. The path that took the turn when a partial heard while Jarvis spoke held an
addressing name ("Addressed by name in …") leaves: since 2026-11-20 it fired 6 times against 319
voice barge-ins and 56 key barge-ins, and the any-sound barge-in and the interrupt key cover it.

**Why:** on the owner's own speech (1200 labelled sentences: 338 logged muted-gate sentences and
862 name sentences from the turn log; grouped five-fold cross-validation over three shuffles,
generated sentences in every training fold) the punctuation rule reached F1 0.71 on the logged
sentences and 0.92 on all, the embedding head alone 0.87 and 0.95, and the shipped head 0.92
(precision 0.90, recall 0.93) and 0.97. One judgement costs 9 to 25 ms on an M1 Pro on the
embedder Jarvis already loads (research/notes/name_classifier.md).

## D-543 The cue never trains the echo canceller

**Status:** accepted, 2026-12-01.

**Decision:** the reference the canceller receives for a block that holds a cue sample.

**Chosen option:** `AudioPlayer` reports through the callback's `time_info.cue` that a block holds
cue samples; `DuplexAudio._pump` writes one flag byte per played sample to a fourth shared ring,
`cue`; `DuplexChild` and `TwoStreamChild` read it and hand the canceller a zero reference for a
flagged block while the speaker plays the cue. The cue's echo stays in the cleaned audio, and its
VAD peak is 0.29 against `vad_start` 0.7.

**Why:** the cue is a pure tone; an AEC3 that adapts to it opens the next reply with a poorly
fitted filter. Replay of the day's echo dumps: the first span after a cue removed 4.2 dB live and
removes 41 dB with the cue kept out of the reference; the median over all 99 dumps is unchanged or
better. Undoing the change is a git revert.

## D-544 The always-loaded tools carry the SDK's alwaysLoad flag

**Status:** accepted, 2026-12-02.

**Decision:** `responder.always_loaded` names the `jarvis` tools whose schemas load with every
System 1 session; the rest of the tools load through `ToolSearch`.

**Chosen option:** `JarvisTools.server()` sets `_meta["anthropic/alwaysLoad"] = True` on the `Tool`
objects the SDK built for the listed names. It reads them from the server's `tools/list` handler
(`instance._request_handlers["tools/list"]`), since the SDK exposes no public route to `_meta` for
an in-process tool. A listed name served by no tool in the run is logged at DEBUG and skipped, so
a switch that removes a tool (`mute` without a listening port, the Safari tools with Safari off)
leaves the shipped list valid. The shipped list is `mute`, `chime`, `lexicon_correct`, `hold_intention`, `drop_intention` and the 14 `safari_*` tools.

**Why:** these tools load with every session, so System 1 calls them without a `ToolSearch` round
trip. The reach pins SDK 0.2.179 in
`tests/brain/test_jarvis_tools.py`; an SDK upgrade fails that test.

## D-545 The defaults and the owner's memory are two named sections of the prompt

**Status:** accepted, 2026-12-04.

**Decision:** System 1's system prompt is assembled from named sections in a fixed order. Each
section opens with a heading that names it, so any part can refer to another by name. The order is
`# Your brief` (`responder.md` with its includes, then the screen paragraph with `automation.screen`),
`# Your character` (the preset essay), `# How you speak and act by default` (the shipped
`config/presets/<preset>.preferences.md`, whole), `# What you remember about <owner>` (MEMORY.md
whole, opening with "Your memory refines the default preferences above and decides wherever they
differ."), then `## My body`, `## Where I live`, `## Your skills` and, for a handover, `## This
conversation so far`. Each section is left out while its file is empty.

**Chosen option:** `StandingSections` (`personality/standing_sections.py`) returns the defaults
section and the memory section as one text, read on each call. `CoreLayers`, `ContextAssembler` and
`AgentPrompt` take it. The agents' prompt holds the same two sections with the same headings and
sentence after `agent.md`. The memory pass reads the defaults under `# How you speak and act by
default`. `responder.md` names both sections in its closing section: the defaults give the shipped
manner for each scope, and the Standing preferences of the memory refine it.

**Why:** each part of the prompt has a name, so a line can refer to another part by its heading,
and the owner's memory stands whole beside the defaults, with its opening sentence setting which
one decides where they differ.

## D-546 The memory pass reads the earliest turns and the exchange summaries, and keeps wishes in a problem file

**Chosen option:** `MemoryPass` reads `TurnLog.earliest_after(last_ts, max_turns)` with
`max_turns` 2000, the earliest kept turns after `memory_pass.last_ts`, so a capped run leaves the
rest for the next run. Each turn line is followed by the summaries of `ExchangeLog.between` stamped
before the next turn, as `(<name>'s tools: <summary>)`. The message carries three fixed texts that
the pass reads and builds on: `# The character` (the preset's essay through `CoreCharacter`, as
System 1 receives it), `# The responder brief` (`responder.md` with its includes resolved and its
`{tool_summary}` line dropped) and `# How you speak and act by default` (the shipped preset, read through
`default_preferences_path`). A lesson that a fixed text already states is written as a reference
to that text by its words or its scope; a lesson that contradicts one is written as the owner's
current preference and ends with `[Overrides: <scope or quoted words>]`. Each run logs the count
of `[Overrides:` lines in the memory file after its write at DEBUG as `overrides=`. Standing
preferences and mistakes take the lesson shape: scope, principle, reason, example, weight. A
`=== problems.md` reply block appends its entries to `problems.md`, the file of capability wishes
and shipped defects.

**Why:** the earliest turns keep every capped run's span contiguous, and the default preferences
join the message, so the pass sees the owner's lines beside the defaults and aligns scopes to them.
`TurnLog.after` keeps the latest turns for `MemorySeed`, which seeds a memory file from the most
recent conversation.

## D-547 Logging: a health log and a debug record

**Chosen option:** Jarvis writes two files in `data/logs/`, each created with mode `0o600` in a folder with mode `0o700`. `jarvis.log` is the health log at INFO. `debug.log` is the debug record at DEBUG and exists when `logging.debug` is on; `config/jarvis.yaml` ships it `false`, and the owner's `config/local.yaml` sets it `true`. `LogSetup` adds both sinks with `enqueue=True` and `diagnose=False`, and it replaces the level setting of D-103.

INFO is health: a line is INFO when it answers whether Jarvis runs correctly, and it fires a few times per run or per heartbeat. The INFO calls under `src/` are fixed by `tests/test_log_levels.py`. WARNING and ERROR mark faults the owner may notice. A recurring routine condition logs at DEBUG. The `Health:` line carries the uptime, turn and reply counts, agents, resident memory, loop lag, the audio mode, the mind, the voice and the usage state, every `logging.heartbeat_min` (15) minutes.

The debug record carries identifiers, counts, names, states, the thresholds with the values compared against them, timings, and each tool's name, outcome and duration. The bus writes each event as `Event: type=<class>` followed by its scalar fields and its string fields named `*_id`, `id`, `name`, `state`, `kind`, `mode`, `reason`, `role`, `label`, `phase` or `outcome`. Message bodies reach no log file: model text, tool arguments and results, memory text and conversation text are kept in the turn log, `TurnLog`. The text a log line holds is the transcript that speech recognition returns, in the audio and speech-to-text lines. Each string value is written repr-quoted.

Each file rotates at `logging.file_mb` (50 MB) or when the local date changes. A rotated file takes the name `<sink>.<creation time>.log`. The raw logs `native.log` and `stalls.log` over `file_mb` get a date stamp at start. `LogRetention` runs at start and at each rotation over `data/logs/`: it deletes each file whose last write is older than `logging.keep_days` (14), then the oldest files while the folder exceeds `logging.max_total_mb` (2048). The live files `jarvis.log`, `debug.log` and `native.log` stay under the sweep. Helper stderr lines of the audio and hotkey helpers are DEBUG lines in `debug.log`, tagged `helper=` and `pid=`; `audio.log` and `hotkeys.log` age out through retention.

The estimated volume with debug on is 50,000 to 80,000 lines, 10 to 20 MB per day, and 150 to 300 MB per fortnight, within the budget. The estimate is unmeasured; the first live run measures the bytes per turn.

**Why:** The health log stays short enough to read in a minute. The debug record joins to the turn log and to the sessions and agents by the `run=`, `conv=`, `turn=`, `utt=`, `gen=`, `session=` and `agent=` ids and by time.

## D-548 A preset is a name; its files load directly

**Status:** accepted, 2026-12-02.

**Decision:** a character preset is a name in `config/jarvis.yaml` under `personality.preset`, `jarvis` by default. The two files of the preset load directly from `config/presets/`: `<preset>.md` holds the character, its front matter the aliases of the assistant's name and its body the essay below the title line; `<preset>.preferences.md` holds the default standing preferences. `jarvis init` writes no file from the preset; its steps are the folders, the models, the bundled plugin and the macOS permissions. Code reads the preset from `config/presets/` only, and Preflight checks that the preset file exists.

**Chosen option:** `preset_path(config_dir, preset)` and `default_preferences_path(config_dir, preset)` in `personality/preset.py` return the two files. `CoreCharacter` reads the preset file on each call through `Preset`, which parses the front matter and returns the essay. `MergedMemory` receives the preferences path from the caller.

**Why:** the essay has one source, so an edit to the preset reaches the next session without a copy step, and the name in config selects the character and its preferences together.

## D-549 `jarvis init` holds the folders, the section and the checks

**Status:** accepted, 2026-12-02.

**Decision:** `jarvis init` creates the data folders, offers the CLAUDE.md section, and reports the models, the bundled plugin and the macOS permissions. `DataFolder` holds the folder list, the manifest and `pending`. The `memory-seed` command is gone; the Brain's first start writes a missing `MEMORY.md` through `MemorySeed`.

**Why:** the one-time backup into `data/backups/pre-lean-<stamp>/` and the memory seed from the old database belonged to the move from the full Jarvis; that move is complete.

## D-550 Conversation style: three kinds of turn, read from the words and learned

**Status:** accepted, 2026-12-03.

**Decision:** the character essay grows a section on reasoning together, in the Socratic sense: Jarvis and the owner think and learn at one table, and Jarvis contributes his own thought as well as drawing out the owner's. Each part of a turn is a task, a question or thinking aloud; a task gets the act, a question its answer first, thinking aloud a partner. Jarvis reads the kind from the owner's words and learns this owner's signals from corrections kept in memory. Brevity and depth go together: one edge case or one generating principle carries the point.

**Chosen option:** the section sits in `config/presets/jarvis.md` after "I am warm with everyone". `config/presets/jarvis.preferences.md` gains eleven lines for reading the turn, questions inside tasks, thinking aloud, ideas in passing, shared news, disagreement, pushing back, judgement and values, agreement, fact checks and leading within a thread, each with a right example adapted from the owner's turns. Four lines narrow their scope ("a why or a request to go deeper", "answering a question", "replying", "corrected on how you work, speak or read his turns"). The joke line leaves its counts to context. A fact is checked when it is stated as known or when a decision or argument rests on it; a fact passing in small talk is judgement. `config/prompts/responder.md` points thinking aloud to the Standing preferences.

**Why:** each kind of turn wants a different reply, the words carry the kind, and each house signals it its own way.

## D-551 Mail drafts: open, add text, close saved or unsaved, list, delete by id

**Status:** accepted, 2026-12-03.

**Decision:** the draft tools are six: `mail_draft_open` opens a new message, a reply or a forward in a Mail window in front; `mail_draft_text` pastes text at the caret of any open draft through the typer, the one path every draft takes; `mail_draft_save` saves an open draft in Drafts and closes its window, answering the saved copy's `id:`; `mail_draft_discard` closes an open draft unsaved and deletes a named saved copy with it; `mail_drafts` lists the open drafts and the saved drafts; `mail_draft_delete` deletes one saved draft by its message id. An open draft is addressed by its `draft:` position in Mail's list and its subject, which the script checks before it acts. `mail_send` sends only an open draft, chosen by its `draft` number and `subject` from the `mail_drafts` listing, after the read-back and the owner's yes. A new email is sent by opening a draft, adding its text and sending that draft; `mail_send` takes no recipients, body, sender, signature or attachments. A draft's body is never set through scripted `content`; open creates the message empty and add text writes it.

**Chosen option:** the open-draft position addresses the draft because Mail reports id 0 for every outgoing message, so `byId` cannot find one. Saved drafts keep their Drafts message id, which Mail reports. The former `mail_compose`, `mail_discard` and draft editing are removed. Sending stays on the `mail_send` read-back and approval.

**Why:** the owner opens a draft, writes into it and closes it saved or unsaved; each tool does one of those acts, and every id comes from `mail_drafts`, so no tool guesses which draft is meant.

## D-552 Mail mailboxes read like a file; threads from headers

**Status:** accepted, 2026-12-03.

**Decision:** `mail_mailboxes` gives each mailbox's name with its unread count: the All mailboxes (All Inboxes, All Sent, All Junk, All Bins, All Drafts), On My Mac, and each account's mailboxes. `mail_list` reads one mailbox newest first, `n` at most 200 and `offset` from the newest, with `unread_only` and `flagged_only`. `MailLister` reads the ids and dates of the mailbox in bulk, sorts them by date in the script, and reads the messages of each page by byId; the total is the count of ids. The reply opens with the range and the total, as in `messages 1-20 of 14,479`. `mail_read` locates a message by byId through a map that each listing fills with the account and mailbox of every message it lists; an id missing from the map is read from All Inboxes. `mail_thread` takes its candidates from the message's own account's inbox and sent mailbox, the newest 50 whose subject, without `Re:` and `Fwd:` prefixes, equals the message's; their headers are read by byId, and a candidate whose read fails is counted and skipped. A message on On My Mac uses All Inboxes and All Sent. The thread holds each message linked to the root through Message-ID, In-Reply-To and References, oldest first. A reply under another subject stays out of the candidates.

**Why:** the owner browses a mailbox as a list, newest first, a page at a time. A bulk id and date read covers the 14,479 messages of All Inboxes, and per-message reads run only for the page shown. The header links are the only link the messages carry.

**Measured on 2026-12-03:** `mail_mailboxes` 1.2 s, `mail_list` 5–7 s on All Inboxes, `mail_read` 0.8 s, `mail_thread` 5 s.

## D-553 Mail sends only a listed draft

**Status:** accepted, 2026-12-03.

**Decision:** `mail_send` sends one open draft, named by its `draft` number and subject from `mail_drafts`, after its full read-back and the owner's yes. A new email is three steps: open a draft, add text, send that draft.

**Why:** the owner reads and checks mail as he goes, and a draft is the concrete step he can watch or trust; one path keeps every body pasted, free of the leading empty line a scripted body carries (measured 2026-12-03).

## D-554 Speech groups queued sentences per engine call and pauses between paragraphs

**Status:** accepted, 2026-12-04.

**Decision:** `SpeechOutput` synthesises a reply's first sentence alone. Each later engine call takes the queued sentences of its lane up to the next paragraph break, a blank line in System 1's text, joined by spaces, and plays them as one player clause. Before the first call after a paragraph break, the player plays a silence drawn from a normal distribution with mean `speech.paragraph_pause_s` (1.0 s) and standard deviation `speech.paragraph_pause_sd_s` (0.15 s), clipped to two standard deviations around the mean. The silence is its own player segment: it belongs to no clause and counts toward no clause's played or received audio. The reply's first audio and last audio carry no silence. The grouping is in the engine-independent path, so Pocket TTS and Qwen3-TTS both take it; the Qwen grouped output is not measured. A playback cut inside a group names the group's clause. A sealed clause credits its played share of its words. An unsealed clause credits the words whose text ends within its played seconds at the engine's speaking rate, `speech.pocket_chars_per_s` (15.5 characters a second, measured 2026-12-04) or `speech.qwen_chars_per_s` (14.0 characters a second, an estimate not yet measured), so a cut 2 s into an unsealed Pocket group credits about 31 characters, rounded down to whole words. The clause's ClauseStarted fires when its words start, after the silence, and its audio length excludes the silence. The transcript keeps each sentence as written, its paragraph breaks included.

**Why:** Pocket pauses at full stops and shapes intonation across the sentences of one call (measured 2026-12-04: a pause of about 0.7 s at full stops). Its time to first audio stays at 0.15 to 0.2 s for 500 words (measured 2026-12-04), so the first sentence alone starts the reply at once and the later groups carry the prosody. The paragraph silence gives a reply its rhythm.

## D-555 Utterance dump records each utterance's audio and timing

**Status:** accepted, 2026-12-05.

**Decision:** `UtteranceDump` saves each utterance the owner speaks under `data/utterance_dumps/<YYYYMMDD-HHMMSS>-<utterance_id>/` as `audio.wav`, 16 kHz mono float, the utterance's audio from its pre-roll to its close, and `meta.json`, with the utterance id, `start_ts`, `closed_ts`, how it closed (`flush`, `close` or `abandon`), every speech start and stop edge with its timestamp, every partial transcript published for it with its published time, its `audio_end_ts` and its text, and the final text when it closed through flush or close. `SpeechInput` hands a copy of the open utterance to the dump at each of those three closes when no dictation runs; the daemon thread writes the folder, and the newest `audio.utterance_dump_keep` (500) folders are kept. `audio.utterance_dump` is off by default and on in the local config.

**Why:** turn-taking measurements need the owner's real utterances under the current architecture, with the VAD edges and the partial transcripts as the bus published them.

## D-556 The final pass leads at a pause

**Status:** accepted, 2026-12-05; the live measurement is pending.

**Decision:** At a VAD stop edge, `SpeechInput` skips `drain()` when `turn_text_only()` holds and its own state is listening: not muted, no muted name search pending, no barge-in candidate, no dictation. `turn_text_only` is `TurnController.final_carries_stop()`, true in `user_speaking` with no backchannel verdict pending. The pending sub-chunk stays in the stream and the batch final covers it. Every other state runs the drain as before.

**Why:** the drain's streaming partial queues on the single `stt` thread ahead of the batch final, and the final waits behind it. Measured 2026-12-05: "Transcript started" to "Transcript read" 0.58 s median, against 0.06 to 0.17 s for a bare final. The target is the bare final's time at the pause. The backchannel verdict reads the partial's words, and the name gate, wake and barge decisions read the streamed text, so those states keep the drain.

## D-557 The reflector keeps threads, and intentions hold by time

**Status:** accepted, 2026-12-06; the acceptance replay of the 2026-12-05 evening and Denis's text-mode test are pending.

**Decision:** The memory pass is the reflector (`Reflector`, `config/prompts/reflector.md`). Each subject of a conversation is a thread, one file under `data/memory/threads/open/` or `closed/`, whose first line is its summary. Wishes and defects are threads marked `Kind: wish` or `Kind: defect`; Problems live as threads, and `problems.md` stays on disk as it was. System 1 receives the thread index and the open clock intentions in its session prompt, under `## Threads` and `## Held for later`, and loads a thread whole with `recall_thread`. The reflector's message holds every thread and neither the index nor the intentions. `hold_intention` takes `text` and `at`; cue intentions reach no model.

**Chosen option:** The reflector's reply carries thread blocks beside the `MEMORY.md` and skill blocks. A plain-text block creates a thread and a block of `MemoryEdits` operations edits the thread of its slug and stores it in the folder of its path, so a path in the other folder moves it. `ThreadFolder` validates each thread path and slug before any write, refuses a new thread whose slug exists in either folder, and writes each file atomically. `Intentions.held` formats the open clock intentions as `<time> | <text>`.

**Why:** A cue intention reached no model: its one consumer, System 2, is absent from the lean Jarvis, and `problems.md` was written and never read. A subject that comes back revises one thread in place, and the wishes and defects sit beside the discussions they came from. One store with one edit path keeps the moving parts few.

**Assumptions:** Sonnet follows the thread block format as reliably as the `MEMORY.md` operations (unmeasured; the acceptance replay tests it). The whole thread texts fit the reflector's message for now; the run logs their count and total characters at DEBUG. The 11 open cue intentions and the 5 `problems.md` entries are converted by hand at deploy, on Denis's word for each.

## D-558 System 1 speaks through the `speak` tool and learns the fate of each line by id

**Status:** accepted, 2026-12-06; the live test is pending. Amends D-540 (a draft's speech lines rewind with the draft, and a rewound draft leaves no id) and D-554 (the paragraph pause is the drawn pause less the time the lane has been idle).

**Decision:** Every word the room hears comes from a `speak` call of System 1, one paragraph in `text`, or `repeat` with the id of an earlier line. Text outside `speak` is System 1's own and silent; `<|nothing|>` as the whole text keeps its meaning. The call's `text` is decoded as the input JSON streams in (`ToolInputDelta`, `SpeakStream`) and reaches speech as sentences tagged with the call's speech id, the last sentence ending in a paragraph break. The call's line takes the next id `S<n>` of the session in `SpeechLedger` at the call's first token, `queued` when `Room.quiet()` holds and `held` while someone speaks; the handler answers `queued as S3` or `held as S4: {owner} is speaking, so you chose to hear {owner} out first`. A queued call returns once `SpeechOutput.unplayed_s()` is under `speech.speak_queue_s` (30 s). Only a cut or held line produces a message. A playback cut marks the cut line `cut` with its played words, the lines before it `played` and the later ones `held`; a superseded listening reply leaves its queued lines `held`; a rewound draft drops its lines. The next message that carries the owner's words opens with `[Listening]` when due and then one `<task-notification>` block per cut or held line, in the CLI's shape (`task-id` the speech id, `tool-use-id` the call's id, `status` `stopped`, a `summary` with where the line stopped or that it was held and can be repeated), each delivered once. A `speak` call shows as the reply text and counts as the text of its step for the queue's boundary; `[Action]` lines, tool rows and `ToolCalled` belong to the other tools. `[Said aloud]` is the record of earlier lines, set to the played words when a cut falls. Ids rise through the process; a new session keeps the lines still queued for playback, so a reply that plays on reaches its own lines. A handler call receives the completed, unanswered line whose text or `repeat` id equals its own, and the end of a query forgets the answers it left open. A line cut while its call was still being written produces one notice that names its played words, without ids. A stop between two calls marks the finished lines `played` and holds the lines still waiting to play. `<|nothing|>` in the plain text of a reply with other plain text yields the bare token alone. `SpeechInput.abandon()` publishes `SpeechAbandoned`, which `Room` reads as the end of the owner's speech. One assistant turn over two utterances replaces both reply entries of the transcript. The fork of a rewound draft repeats every message text sent after its anchor (`Reply.since_anchor`), the draft's own last. The TUI shows Jarvis's words as an entry of the transcript from the first clause of an utterance, growing with each clause and replaced in place by the recorded turn; the live area holds the owner's partial only.

**Why:** the owner can ask what Jarvis said and where it stopped, and a line that stayed unheard (held, cut, or rewound away) is a fact in the session that System 1 reads by id. The CLI renders a `<task-notification>` in a user message as the outcome of an earlier call (measured 2026-12-06, two models, idle and mid-turn, `research/notes/speak_study_background.md`), so the notices reuse a shape the model reads. The queue cap bounds audio queued ahead of playback to 30 s, which covers up to about 10 s of System 1 thinking between two calls with margin; the value is an assumption the owner tunes. The pause after a paragraph is the drawn pause less the idle time of the lane so a paragraph that arrives late starts after the drawn pause counted from the lane's silence. `tests/sdk/test_live_speak_contract.py` (marked `sdk`) pins the CLI behaviours the design reads: the transcript stores the call and its result, input fragments arrive before the call completes, and an injected notice with the call's id reads as the outcome.

## D-559 EmbeddingGemma on MLX is the one embedding model

**Status:** accepted, 2026-12-06; Part 2 of the reflex plan builds on it.

**Decision:** One text embedding model is loaded per process: `mlx-community/embeddinggemma-300m-bf16` (EmbeddingGemma-300M, 768-d) through `mlx-embeddings` with `mlx-lm`, at the snapshot `EMBED_REVISION` in `models/`. `Embedder.embed_texts` is the only embedding path; `TurnLog` writes no `turn_vec` row, and `turn_vec` stays in the schema unwritten. fastembed and nomic-embed-text-v1.5 leave the project.

**Chosen option:** `Embedder(model_name, cache_dir)` over `mlx_embeddings.load`; the model's output `text_embeds` is unit-length, so the embedder returns it unchanged. The address classifier uses the `CLASSIFICATION` prefix (`task: classification | query: `) and `C=64` with balanced classes.

**Basis:** Step 1 of the reflex plan measured the load on a worker thread at 1.20 s and embeddings from the event-loop thread at 8.5 / 9.8 / 18.5 ms for 4 / 25 / 120 words. `mlx-embeddings` loads the Gemma weights only with `mlx-lm` present. The address classifier, trained on the owner's 1,200 labelled sentences and 1,181 generated ones, scores on the shipped head (mean F1, log / all): nomic 0.916 / 0.974 at C=16; EmbeddingGemma 0.913 / 0.977 at C=64.

## D-560 The reflex: a content-free opener that plays first when the turn commits

**Status:** accepted, 2026-12-06; the acceptance run and Denis's live test are pending. Amends D-540 (a draft's opener line rewinds with the draft) and D-558 (an opener is a `speak` line of the session that the model did not write).

**Decision:** At the pause that sends the owner's words to System 1 (`turns.start_silence_s`), a softmax head on the EmbeddingGemma vector of the owner's words since the anchor picks one of nine classes (greeting, presence, task_ack, understood, thinking, thanks_received, goodbye, good_night, silence). A class other than `silence` whose probability reaches `reflex.threshold` draws a phrase from `config/presets/<preset>.reflex.yaml` (greetings by time of day, with and without the owner's name). The phrase is the first line of System 1's reply: the session holds it as a `speak` call answered `queued as S<n>` (a `queued` ledger line), and System 1's turn starts behind it. Nothing of a reply plays before `turns.commit_silence_s` (1.0 s) of silence after the owner's last word; at the commit the opener plays first, from a clip rendered at startup, then System 1's lines. Speech inside that second rewinds the draft, opener included. At most one opener plays per reply: once an opener's audio plays the reflex stays off until that reply ends or is interrupted. `reflex.enabled` switches it.

**Chosen option:** The injection plumbing of `research/notes/reflex_injection_test.md` 1d, in `SdkSession.ask(prompt, injected)`: the owner line as a user message with `shouldQuery: false`; the CLI's zero-turn `ResultMessage` (metered, not yielded); then the assistant `speak` tool_use (carrying the session's model name, which the SDK's message parser requires of the echo) and the user tool_result. The CLI's echo of the injected call is skipped by its id. The opener is a `SpeechLedger.inject` line: `queued`, with its text, outside the handlers' ready list. The opener's unit reaches the reply with the query's first message, after the CLI accepted the query and the injected lines; an interrupt before the acknowledgement ends the `ask()` with nothing written; the session's rewind point skips the CLI's echo of the injected call. Typed lines run no reflex. The reflex's DEBUG line carries the utterance id and the judged text for retraining. The commit floor is one rule in `UtteranceTracker.advance`, so it applies to every reply. `SpeechOutput.keep` renders each phrase once into a clip that a group of that text plays; `AppLifecycle` renders the clips as a background task right after startup.

**Why:** the owner hears a fitting first sound about one second after he stops, System 1 continues behind it without repeating it (the transcript order user, assistant `speak`, user result makes the opener System 1's own line; 0 repeats in 88 fitting runs), and the replies that need thought lose nothing. The classes come from the first sentences of System 1's own replies since 2026-11-26 (`research/notes/reflex_study_classes.md`); short answers stay with System 1.

**Assumptions:** The injection plumbing relies on the CLI's `shouldQuery` field and its zero-turn acknowledgement, undocumented in CLI 2.1.337; `tests/sdk/test_live_reflex_injection.py` fails the day either changes. `reflex.threshold` 0.94 comes from the held-out report of `tools/train_reflex.py --labels` (the lowest threshold with false openers on held-out silence under 5%: 4.7% of 870 turns); the weights are fit on 1,102 owner turns labelled by Sonnet from the class definitions (`research/notes/reflex_relabel.md`) and 694 invented sentences (`tools/reflex_examples.py`, free of the owner's sentences and of names from his turns). Held-out macro recall over the eight opener classes is 0.44; `task_ack`, `understood` and `thinking` recall stays low (0.31, 0.17, 0.14), and 95% of unfinished drafts judge as silence. The clips render once at startup with the owner's name known then.

## D-561 The echo reference is the played block less the cue; the reflex's phrases address the owner as "sir"

**Status:** accepted, 2026-12-16; Part A of the reflex round 2 plan. Amends D-543 (a cue block reaches the canceller with a zero reference) and D-560 (the phrases and their `{owner}` placeholder).

**Decision:** The cue ring of the audio helper carries the float32 samples the player mixes into each block, zeros where no cue plays. The helper's reference for a block is the played samples less those cue samples; the canceller's far end and the block `EchoReset` judges are that reference. A block that holds only a cue gives zeros, and a block with speech keeps the speech as its reference. The reflex's phrases are written with "sir" in place of `{owner}`; `Reflex` no longer takes the owner. An utterance of more than `reflex.long_words` (40) words draws the `long` phrase of its class where the class has one. The preset's keys are the nine head classes, each holding the phrases of its class in the reflex table.

**Chosen option:** The cue samples travel with the played samples through the rings, so the reference is computed where the played block is. `AudioPlayer` reports the mixed samples through `time_info.cue` in the same callback that writes the block.

**Why:** A cue mixed into a block that also carries speech made the canceller treat the whole block as a cue, so the speech's echo reached the canceller with no reference. Every phrase carries the owner's form of address in its text, so the placeholder has no work left.

**Not in Part A:** The bare-vocative rule ("Jarvis." alone while listening, woken by name) is not built: a muted "Jarvis, you there?" gets the wake chime and its presence phrase, and speech within the commit floor rewinds the opener. The phrases of the other table classes wait for the head that emits them (Part B).

## D-562 The reflex head reads the window of the utterance, its word count and an optional hidden layer; the phrases follow the v2 table

**Status:** accepted, 2026-12-16; Part B of the reflex round 2 plan, the code. Its head shape and its single threshold are superseded by D-564. The trained weights and the window values follow the experiment. Extends D-560 (the classes and the phrases) and D-561 (the phrases address the owner as "sir").

**Decision:** `ReflexHead` reads the layers its npz file holds: a softmax over the classes the file names, optionally one hidden layer (linear, layer norm, ReLU) and `log(1 + words)` appended to the vector. `Reflex` embeds `EmbedWindow` of the utterance (`reflex.window_words` words, `tail` or `head_tail`, null for the whole utterance) and passes the utterance's whole word count to the head. The preset holds 23 speaking classes and two phrase-less classes, `silence_unfinished` and `silence_not_for_me`; a class without phrases draws no opener. An utterance of at least `reflex.long_words` words draws the long variant of its class.

**Chosen option:** `tools/build_reflex_dataset.py` writes `<data>/reflex/real.jsonl` and the splits `real_val.jsonl` and `real_test.jsonl` from the turns table (read-only), assigning each conversation to a split by the parity of its SHA-256 digest. `tools/train_reflex.py` trains either head shape with torch on `synthetic/*.jsonl`, takes the labels of the real turns from a JSON file, tunes the threshold on `real_val` and reports on `real_test`. The round-1 synthetic examples map onto the v2 classes: presence to presence_check, task_ack to task_action, thinking to deep_question, thanks_received to thanks, short questions to quick_question, statements to statement, opinions to opinion_request, unfinished fragments to silence_unfinished.

**Why:** A class's phrases are drawn by the code from the preset; the promise of each class is a note beside its phrases and carries no code path. The length has a measured relation to the embedding in the owner's turns (the plan's ridge fit on the week's turns), so the head reads the word count as an input and the length selector draws the long variant. The window and the hidden layer are compared on real turns, so both are configuration and layer shape in the file, not constants in code.

**Assumptions:** The shipped `reflex_head.npz` carries the nine round-1 classes, which the v2 preset lacks; with `reflex.enabled`, the `Reflex` constructor raises `ValueError` naming them until new weights ship. `window_words: null` leaves the shipped head's input unchanged. A trained head works with the window and the words input the trainer printed, so `reflex.window_words`, `reflex.window` and the weights ship together. The promise confusion of the report is not computed by the trainer, since promises stay out of the code.

## D-563 Every submission is a draft of the whole utterance; tool calls wait for the commit

**Status:** accepted, 2026-12-16; Part C of the reflex round 2 plan; Denis's live test is pending. Supersedes D-540 where it keeps a submission at `turns.unit_sentences` and queues later pieces (`turns.unit_sentences`, `turns.queue_sentences`, `Reply.tail`, `Reply.acted`, the `_queued` list with its joins at a tool call, at the reply's text, at the reply's end, at the playback and at the commit, `ResponderSession.append`, `on_text`); keeps D-540's draft, anchor and `[Listening]` definitions. Amends D-558 (a held line's notice carries the line's first words; every speak line's text is logged with its id) and D-560 (the reflex judges the whole utterance).

**Decision:** Every submission of the owner's words before the commit is a draft. A piece cuts the draft that writes and takes the fork of the session rewound to the anchor, the end of the last committed turn; the fork's first message holds the whole utterance since the anchor, so the session receives an utterance of any number of pieces as one message. `Reply.since` holds the whole utterance so far and the reflex judges it. `Responder._rewinds` holds while the reply is listening, streaming, anchored, unreleased and unplayed. A tool call of System 1 other than `speak` and `ToolSearch` waits at a `PreToolUse` hook (`CommitGateHook`, installed by `ClientFactory` for the responder through `gate`) for the verdict of its reply: `Reply.decide(True)` when `mind()` releases the reply, `decide(False)` when a later piece or a cut replaces it; the hook answers `{}` on True and a deny with the reason "The owner kept talking; this turn was replaced." on False. A reply that starts `live` (a typed turn, an injection) is decided True. A decided reply keeps its verdict through `yield_floor`: a tool call after the commit runs. The hook's matcher timeout is `COMMIT_WAIT_S` (600 s). After the commit, speech over a released reply takes the `yield_floor` path: the opener and every line that played or stopped reach the session as notices, the owner's words before them, the opener, and his words after them arrive in spoken order. The notice of a held line reads `Speech S3 held, it began "<first eight words>": you chose to hear Denis out first; repeat S3 when it still fits`. `ResponderSession` logs `Speech text: session= line= text=` at DEBUG when a call completes and when an opener is injected, and `Speech text: session= line= cut text=` when a query ends with a speak call still being written. A piece that supersedes a draft that never reached the session (its query still waiting for the lock or the connection) sends the whole utterance since the draft (`Reply.since`) in its own query, and `[Listening]` follows only a draft that had started to write. A superseded draft's reflex opener line that never played leaves the ledger with no held notice.

**Why:** D-540's reasons, weighed. (1) Pieces queued against a finished reply waited for the bound or the commit (up to 32 s after a `<|nothing|>` reply, log 2026-11-30 16:30-16:31) and a queued piece resolved with an older reply's outcome: the queue leaves, so the wait and the stale outcome leave with it. (2) Drafts give a ready reply at every pause: every submission is a draft and every pause keeps its ready reply. (3) Anchors keep three sentences of owner context out of the rewind: the fork reopens at 0.34 s plus 0.1 to 0.7 s on the first token, paid while the owner still speaks (`research/notes/r12_rewind.md`), and resending the whole utterance at each pause sent 11,652 to 30,840 words over the owner's five longest monologues (36 to 53 pauses each), about 15k to 41k uncached tokens on the subscription; Denis accepts that cost for a reply that answers the whole utterance. (4) The queue kept System 1 silent while words waited: speech plays only from the commit and draft lines open `held`, so System 1 is silent in the same way. The keep path ran tool calls during the owner's speech (D-483); a tool call that acts in the world before the commit cannot be taken back, and a held call can, so every call waits (`research/notes/held_lines_study.md`: a 187-word utterance on 2026-12-11 left twelve held lines in one turn, six dropped at fork switches). The notice of a held line carried the id only, and the speak lines' text left no record in the log.

**Assumptions:** The 600 s hook timeout is an assumption: the wait ends at the next pause or the commit, and a 75 s wait passed in a live check (`tests/sdk/test_live_commit_gate.py` pins hold and deny against the CLI). The notice names eight words (`HELD_WORDS`), an assumption Denis tunes. `ClientFactory` hands the commit gate to `ChromeHook`, whose call waits for the gate first and runs `ready()` (which opens Chrome) only for a call the gate passes; PreToolUse hooks run beside each other, so the order lives in one hook. A browser call held at the gate opens nothing, and a denied one never opens Chrome. A reply that reaches a tool call first, with no speech waiting, still commits at the floor and `UtteranceTracker.advance` still interrupts a committed reply with no speech waiting; System 1's first call is `speak` by its prompt.

## D-564 The reflex is a speak gate and a class head; a family fallback plays when the class is unsure

**Status:** accepted, 2026-12-16; Part B amendment 12 of the reflex v2 plan. Supersedes the head shape of D-562 and the single `reflex.threshold` of D-560 and D-562.

**Decision:** The reflex reads one embedding of the window of the owner's words (the first 175 and the last 175 words, the whole text at 350 words or fewer) and runs two linear heads on it. The gate is binary, speak against silence, and fires at `reflex.gate_threshold`. The class head covers every class of the preset, with presence_check and vocative merged into presence_check. Its probabilities over the speaking classes are renormalised; the top class plays its phrase when its probability reaches `reflex.class_threshold` (0.4), and below it the fallback phrase of the speaking family with the highest summed probability plays. Each class of `config/presets/jarvis.reflex.yaml` carries a `family` (done, now, wait or silence), and the file holds one fallback phrase per family. `reflex.long_words` is 30. `ReflexHead` is a linear softmax; the hidden layer and the length input of D-562 are removed.

**Chosen option:** `tools/train_reflex.py` fits both heads with class-balanced logistic regression (C = 4) on `synthetic.jsonl` and `real.jsonl` under `<data>/reflex/`, reusing `emb.npz`, and writes `src/jarvis/reflex/reflex_gate.npz` and `reflex_head.npz`. The gate threshold is the lowest value at which the gate fires on at most 5% of the real silence rows out of fold, in five folds grouped by conversation; each fold trains on the synthetic rows and four fifths of the real rows and scores the held-out fifth. The trainer prints the threshold, the false openers and the coverage, and `reflex.gate_threshold` carries the value. The preset's default line that tells System 1 to open a task with "On it" leaves `config/presets/jarvis.preferences.md`; the reflex carries the opener. `tools/build_reflex_dataset.py` and `tools/reflex_examples.py` are removed: the trainer reads the two JSON Lines files directly.

**Why:** The single 25-class threshold covers 0.28 to 0.32 of finished turns at 5% false openers on the experiment's splits; the gate covers 0.42 at 5% on validation, and the class head's fallback turns the low-probability turns into the family line most often right (`research/notes/r16_two_stage.md`).

**Assumptions:** The family of each class is the experiment's (`PROMISE` in `data/reflex/scripts/lib.py`). The fallback phrases are not rated. The out-of-fold false-opener rate is measured on the real rows (the trainer's printout); the val-to-test drift of the experiment (0.049 to 0.078 at 5%) indicates that new turns may differ. `reflex.class_threshold` 0.4 comes from the experiment's grid over the class threshold, not from cross-validation.

## D-565 The reflector keeps agreed text and closes threads by the next step; the character defends or concedes in two shapes; Mail reads the box first

**Chosen option:** Each thread holds an `## Agreed text` section with the last wording, figure or date the owner approved, verbatim. `Open questions` holds only what the owner left unsure; the reflector's own checks are done in their turn, and its own views sit under `Said`. A thread closes when its discussion ended with the next step known, when its action is done in the world, or when the next step is the owner's alone. A waiting-on item stays open until its date and closes by default on the day after. Each run reviews every open thread against today's date and changes a thread only through a turn about its subject or a change in its own state. A reply holds a timed intention through an `intentions/<thread-slug>.md` block: its first line is `due: YYYY-MM-DD HH:MM`, and code stores the rest as an open clock intention in `IntentionStore`; a thread slug holds one open intention (the kv key `memory_pass.intention.<slug>` names it), and a new block for the slug closes the earlier one as dropped. The character (`config/presets/jarvis.md`) answers a challenge in one of two shapes, holding the view with its reason or giving way with the mistake, why it was made and why the owner's version is better; a position stays until both agree it was wrong. `responder.md` holds five example replies in varied subjects, one rewritten from the owner's real turns. The Mail tool descriptions point a search for an email to the Sent mailbox or the named mailbox first, and `mail_search` serves an unknown box.

**Why:** The round-16 review found the last agreed wording lost across a thread's revisions, threads closed while their reply was still due, and agreement given without a reason (`research/notes/accumulated_week_study.md`, Pair D). The thread rules and the character state the moves the owner's corrections asked for, and the timed intention is the only path the reflector has to a time.

**Assumptions:** The reflector follows the new sections when it runs on the real model; the acceptance run on a scratch copy of the week (every untouched thread byte-identical apart from a closing) is not yet measured. The example replies are invented, so the model learns the move and not a wording.

## D-566 Reflex v3: sentence segments, the assistant's previous line and a sympathy class

**Status:** accepted, 2026-12-17; round 16, reflex v3 Parts A to B2. Supersedes the input of D-564 (one embedding of the utterance window); its gate, class head, family fallback and thresholds stand.

**Decision:** The orchestrator decided the following.
- The preset holds 25 classes; `sympathy` (family now) joins the 24 of v2.
- The previous line of the assistant is an input: `ReflexInput` renders its last 60 words, aliases of the name read as the name.
- The owner's words are the 350-word `head_tail` window split into sentence segments (G1): sentences over 40 words are cut into 25-word chunks, at most 8 segments. The vector holds the mean of the segment vectors, the vector of the last segment, the vector of the previous line (zeros when absent) and the flag `has_previous`: 2,305 values (`ReflexFeatures`). The gate and the class head stay two linear softmaxes (C = 4).
- The real rows carry half of the training weight (`real_share_weights`: class balance within the synthetic and within the real rows, then the sources scaled to 0.5 and 0.5).
- The synthetic rows are the validated generated rows plus programmatic unfinished prefixes (`tools/reflex/drafts_cut.py`: a speaking row of at least 12 words cut at a function word becomes a `silence_unfinished` row).
- `reflex.window_words` and `reflex.window` leave the config; the window is fixed inside `ReflexInput` and the weights are trained on it. `reflex.gate_threshold` is the value `python -m tools.train_reflex` prints.

**Chosen option:** G1 over the plain window (S0) and over the network heads. The experiment note (`research/notes/r16_reflex_v3_experiments.md`; out of fold over 1,781 real rows at 5% false openers, real share 0.8, dataset `v3cut`) measured coverage S0 0.661 [0.573, 0.731], G1 0.835 [0.758, 0.884], G2 (a network over the same segments, 3 seeds, 60 epochs) 0.873 [0.776, 0.927], E2 (screen, 25 epochs) 0.911 [0.769, 0.950]. Paired, G1 minus S0 is +0.174 [+0.085, +0.240]; G2 minus G1 is +0.038 [-0.008, +0.083]; E2 minus G1 is +0.076 [-0.017, +0.117]. The rule: a more complex model ships when its paired coverage gain has a lower bound above zero. G1 passes against S0, G2 and E2 fail against G1, so G1 ships.

**Why:** Coverage at a fixed false-opener rate is what the owner hears as a reply that opens at the right time; the sentence segments carry the gain, the previous line adds little to the class head (exact class 0.60 for S0 and G2). G1 names the exact class slightly less often than S0 (paired exact class among fired rows -0.040 [-0.078, -0.004]; over all speaking rows -0.034 [-0.059, -0.007]), a cost the coverage gain outweighs.

**Assumptions:** The real rows are one speaker; the weight share 0.5 is a middle value between the experiment's 0.8 (best coverage) and the synthetic held-out cost of a high share (G1 coverage on synthetic rows falls from 0.832 to 0.692 at 0.8). The shipped weights' out-of-fold figures (trainer, real share 0.5, `v3cut`): `reflex.gate_threshold` 0.761 gives false openers 0.049 and coverage 0.843; among fired speaking rows the exact class is 0.587, the right promise family 0.789 and the wrong promise 0.211.


## D-567 Reflex v3.1: MLP heads, backchannel silence, sharp labels, twins and long turns

**Status:** accepted, 2026-12-17; round 16, reflex v3.1. Supersedes the heads and the class set of D-566; its input (sentence segments capped at 8, the previous line's last 60 words) stands; `reflex.gate_threshold` moves from 0.761 to 0.928.

**Decision:** Denis's words: "Usually okay/yeah can be ignored. Usually it is parakeet generating words when non where said! Like that is a clear example of a thing to stay silent and at this point we added context ot be able to distingsuih that". The orchestrator decided the following.
- The preset holds 26 classes: `silence_backchannel` (family silence, no phrases) joins `silence_unfinished` and `silence_not_for_me`. Closing backchannels ("okay", "yeah", "mm") after a result, a finished answer, an explanation or an apology, and stray one-to-three-word fragments with nothing addressable take it; after an offer, proposal or read-back the label is `go_ahead`, after a question `statement`.
- `ReflexFeatures` holds the mean, the last and the maximum of the segment vectors, the previous line's vector and the flag: 3,073 values. Both heads are the harness's `mlp_two`: one hidden layer of 256 units with GELU, a gate unit and a class layer. `ReflexHead` reads `w1` and `b1` from the weight file when present; the numpy forward uses the exact GELU (`scipy.special.erf`) and matches torch within 1e-5. `tools/train_reflex.py` trains the net in torch (4 threads, AdamW 1e-3, weight decay 0.01, dropout 0.2, batches of 256, up to 40 epochs, early stopping on a tenth of the synthetic groups, real share 0.5) and writes each head's file with its own copy of the hidden layer.
- The training rows are `synth_sharp` (the votes of the backchannel relabel and the sharp boundary relabel of the eight confused class pairs), `synth_cut`, `synth_twins` (4,489 contrastive rows) and `synth_long` (1,500 spoken turns of 41 to 300 words) with `real_sharp`. `tools/reflex/` holds the steps (`v31_*`) and their briefs.
- The user segments keep the first 2 and the last 6 (at most 8). The 16-segment cap scored the same within noise and doubles the Gemma batch on long turns (p90 105 ms over 40 words).

**Chosen option:** `mlp_two` over the best linear head. Paired on the real rows out of fold, coverage +0.082 [+0.046, +0.126] and exact class over all speaking rows +0.009 [-0.006, +0.022] (`research/notes/r16_reflex_v31_arch.md`). The sharp labels, the twins and the long turns moved the real-row coverage inside the noise (twins -0.020 [-0.044, +0.015]; twins and long -0.015 [-0.052, +0.022]) and raised the exact class on the independent test set by 0.006 to 0.007; they stay as data of Denis's vision (turns judged by their act).

**Independent test set:** the synthetic test set (8,372 clean and 8,778 speech-to-text rows, checked for novelty against the training rows) gives exact class 0.91 over the speaking rows and coverage 0.741 clean and 0.233 on the speech-to-text copies at the real-row threshold. The copies carry 2.4 artifacts each, 3.4 times the measured rate, and a dropped final stop and a lowercase start, the marks the training data pairs with unfinished turns, hold most of the loss (`research/notes/r16_reflex_v31_stt_check.md`).

**Out-of-fold figures of the shipped weights** (trainer, real share 0.5, v3.1 rows with twins and long turns): `reflex.gate_threshold` 0.928 gives false openers 0.049 and coverage 0.880; among fired speaking rows the exact class is 0.619, the right promise family 0.819 and the wrong promise 0.181. The harness's `mlp_two` on the same rows has coverage 0.884 [0.816, 0.930] at threshold 0.888.


## D-568 The Embedder owns its worker thread

**Status:** accepted, 2026-12-17; round 16, reflex v3.1.

**Decision:** The orchestrator decided the following.
- The `Embedder` owns a one-thread executor named `embedder`. Every load and every embedding of the process runs there, one at a time.
- `await Embedder.embed(texts)` serves loop code: `Reflex.opener` and `Responder._opener` are async and the opener enters the query as before. `Embedder.embed_texts(texts)` serves synchronous callers (the address classifier, the trainer and tools): it submits to the executor and waits, and runs inline when called on the worker thread itself (the warm-up inside the load). `load_async` loads on the worker at startup; `close` stops it at shutdown.
- The address classifier and its chain (`NameGate`, `MutedNameSearch`, `SpeechInput._process`, `TurnController._submit_text`) stay synchronous: its muted path is per-block audio code on the loop, and a judgement of about 9 ms on 20-word windows costs the loop what it cost before.

**Why:** On the loop a reflex judgement stalls the loop for its whole length (loop lag p50 37 ms, max 101 ms over 200 real rows; the loop carries the Textual UI, the bus, the turn ticks and the Silero VAD per block). On a one-thread executor the loop lag stays at idle level (p50 0.7 ms) with the same judgement latency (p50 35 to 38 ms), and two MLX calls into the embedding model never overlap (`research/notes/r16_reflex_v31_loop_study.md`). After the change, the real `Reflex` awaiting the real `Embedder` (section "After the change" of that note): judgement p50 29.0 ms, loop lag during judgements p50 0.66 ms, p99 1.9 ms, max 3.6 ms; with a second MLX thread on the GPU judgement p50 119.0 ms, loop lag p99 7.8 ms, max 27.1 ms.
## D-569 New words stop a committed reply at its next step boundary; the anchor moves with each completed step

**Status:** accepted, 2026-12-17; the interrupt-after-commit plan (`plans/r16_interrupt_after_commit.md`, orchestrator amendments 1 to 3). Amends D-563 (a decided reply keeps its verdict through `yield_floor`; the anchor is the end of the last committed turn) and D-540 (a piece that arrives over a running reply). Numbered after D-568; renumber at merge when another branch took it.

**Decision:** The owner's words reach System 1 after the last completed step of the committed reply: a completed step stays in the session, an unfinished one stops, and the session's rewind point is always the end of the last completed step. The owner's sequence: sentence 1, interrupt, rewind; sentence 2, interrupt, rewind; sentence 3 commits; tool 1 runs and finishes; tool 2 starts; sentence 4 interrupts (tool 2 finishes first when it executes, and stops at once when it is being written or held); the new reply anchors after the last completed step; sentence 5 interrupts that draft and forks at the same point.
`Responder._cut` interrupts a reply whose verdict is True through `ResponderSession.interrupt_after_step(turns.step_wait_s)`, which waits for the open tool calls to answer and then interrupts; every other reply and `close()` interrupt at once. `_deliver` cuts every running reply (a `live` committed reply included, which covers typed text over a running tool). `_rewinds` requires `not committed`: a committed reply never opens or takes a fork. `mind()` calls `ResponderSession.keep_turn()` at the commit, so a committed reply that completed no step still keeps its message in the anchor. `SdkSession.point` is the end of the latest completed step: a main-thread assistant message with no tool call and some block beyond thinking, or the tool-result message that answers the last open call the session saw issued, skipping the injected opener call; messages read after `interrupt()` or `abort()` leave it; `keep_prompt()` moves it to the latest prompt echo while no step followed the echo. A typed piece is a committed turn: its reply starts decided True, so its tool calls pass the gate, and it interrupts the running reply at the step boundary as a voice piece does. The reply to any piece after the commit is a draft under D-563. `turns.step_wait_s` is 60.0.

**Measurements** (haiku, `ClaudeGateway.open`, probes of the plan; `tests/sdk/test_live_interrupt_steps.py` pins them): a complete executed call records `assistant[tool_use]`, `user[tool_result]` and the stream's `UserMessage.uuid` equals the transcript entry's uuid; an interrupt while an in-process tool executes cancels the handler (`CancelledError` 15 ms later) and the transcript holds the call, a rejected result "The user doesn't want to proceed with this tool use" and the marker `[Request interrupted by user for tool use]`; a call held at the gate is cancelled by the interrupt and its handler never runs; an interrupt between steps keeps call 1 with its real result and rejects call 2; a call still being written leaves nothing in the transcript (`research/notes/speak_study_interrupt.md`); a fork resumed at a tool-result uuid keeps the result, and one resumed at the `tool_use` message reports it missing; with `replay=True` the prompt echo carries the uuid of the transcript's prompt entry.

**Assumptions:** A1 the owner's trigger "sentence 4 arrives" is a piece sent at a pause. A2 a committed reply's call executes from its `ToolCall` event. A3 `speak` and `ToolSearch` finish well under a second, so the wait ignores `speak`. A4 a built-in tool (Bash, WebFetch) killed by the interrupt behaves as the in-process tool (unverified). A5 `turns.step_wait_s` of 60 s is a guard Denis tunes; a longer tool is cancelled and recorded as rejected. A6 the stream carries no tool-result echo of the opener's injected call, or one whose id the session skips (unverified; the live file runs no opener). A7 a committed reply with no assistant message and no tool result when the interrupt lands has its prompt echo in the stream (`replay=True`). A8 `[Listening]` keeps its meaning after a step interrupt; the transcript's marker and rejected result carry the stopped call.

## D-570 The session holds exactly what happened in the world

**Status:** accepted, 2026-12-17; the one-rule plan (`plans/r16_one_rule_turns.md`). Supersedes the held, cut, notice and `repeat` parts of D-558 (`held` and `cut` statuses, `SpeechNotice`, `Room`, `SpeechAbandoned`, the `repeat` field of `speak`), the post-commit parts of D-563 (a released reply that yields the floor and runs on) and the pause-triggered interrupt of D-569, keeping D-569's moving point and `turns.step_wait_s`. Numbered after D-569; renumber at merge when another branch took it.

**Denis, 2026-12-17:** "We should have one clear system. We no longer should have any queuing. ... if you committed and I start speaking, you rewind immediately as soon as my new words come in. You don't wait for me to finish to rewind because otherwise that gives him time to do stuff." "A tool call that run can't be rewound. Generated text can (ah we have the speak tool now! ... Yes the speak tool should be rewound...)". "Yes barge in is the right thing here. That is a separate system and should be reused rather than a new mechanism for this."

**Decision:** System 1's session holds the owner's words, the actions that completed and the speech he heard. A barge-in (voice, key, speech before the answer's audio, addressed typed text) calls `Responder.stop(cut)` through `ReplyRunner.stop()`. A draft is cut at once and rewinds at its next piece (D-563). A committed reply marks the lines the cut shows played, lets the executing tool call answer (at most `turns.step_wait_s`; a call not yet started never executes), is interrupted, and the conversation continues on a fork resumed at `ResponderSession.kept_point(played)`: the latest of `SdkSession.steps` that answered a call other than `speak` or whose answered `speak` calls all played in full (whichever step is later), the prompt echo when none qualifies. The speech lines after the point leave the ledger; the reply's `[Said aloud]` line holds the words the room heard; the next draft chain anchors at the point. A fork that fails to open leaves the session as it is and opens the next message with `[Listening]`. The owner's sequence: sentence 1 and 2 rewind; sentence 3 commits; tool 1 finishes; tool 2 starts; sentence 4 stops it, the session keeps sentence 3 and tool 1, sentence 4 goes in after them; sentence 5 before any action is a draft rewound to that point.

**Removed:** `SpeechNotice`, `Room`, `SpeechAbandoned`, `SpeechLine.repeat_of/spoken/reported`, the statuses `held` and `cut`, `SpeechLedger.held/cut/deviations/text`, the `repeat` field of `speak`, `Responder.yield_floor/interrupt`, `ResponderSession.keep_turn`, `CommitSequence.tool_text`, `ResponderPort.tool_running`, `YIELDED`.

**Assumptions:** A fork at a step boundary that precedes answered `speak` calls removes those calls (`tests/sdk/test_live_interrupt_steps.py` pins it); speak lines play in the order of their calls; an opener's injected call counts among the calls answered at every step, so an unplayed opener leaves only the prompt echo to keep; `Responder.stop` closes the reply's tool gate and returns, and a responder task waits for the executing call (up to `turns.step_wait_s`), interrupts and rewinds; the turn controller goes on meanwhile and every query of the responder waits for that task.

**Orchestrator's resolution, 2026-12-17 (verification of a59b7ac):** Denis ranks "a tool call that ran can't be rewound" above the rewind of unheard speech. The kept point is the latest step that completed a non-`speak` call or whose `speak` calls all played, whichever is later; a `speak` line before a kept action stays in the session and the next `[Said aloud]` record states what the owner heard of it. A stop of a committed reply that has not reached its stream cancels it and sends no query. At a stop the reply's tool gate closes: every later `PreToolUse` check of that reply denies, and the wait covers only calls that passed the gate. The controller is not held during the wait.
