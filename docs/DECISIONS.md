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

**Status:** decided by Denis; E6 pending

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

**Status:** decided by Denis

## D-083 The memory pass keeps task ids

**Date:** 2026-11-11

**Decision:** Which task identifier the sleep ingest and the lessons capture read.

**Chosen option:** The transcripts of the memory pass and the lessons capture keep task ids (`K-...`) in the delivered-answer lines, the `[Task]` lines and the task table, as `config/prompts/sleep_ingest.md` and `config/prompts/lessons_capture.md` describe them. Core numbers are reused across tasks, so an id identifies one task for the whole record.

**Basis:** Denis's decision on 2026-11-11 (`docs/PLAN.md` section 7); core numbers repeat once a task ends and task ids are unique.

**Status:** decided by Denis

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

**Status:** decided by the orchestrator

## D-090 Language judgement belongs to the models

**Date:** 2026-11-12

**Decision:** Where the judgement of what words mean lives.

**Chosen option:** Every judgement of language is a model's, made in its prompt. The appraisal pass reads the conversation's turns and judges the owner's reactions; the character pass and its verifier judge drift and epistemic claims from `personality_character.md` and `personality_verify.md`; the memory prompts state that task progress lives in the task records and an episode records what was learned, decided and promised; and System 1's reply is spoken as written. `TurnSignalDetector` reads turn fields and embeddings alone, for interruption and engaged follow-up. `memory/injection_scan.py` is the one pattern list, the security guard against injected instructions from untrusted sources (D-057). Code moves text, records facts, routes events and measures time.

**Alternatives considered:**
1. Word lists and regular expressions over replies and memories: they miss paraphrases and fire on ordinary words.
2. Code that filters or trims model output: the model's text is the content.

**Reason:** The models read the text and judge it; the prompts state each rule as a positive instruction (D-067, D-069).

**Status:** decided by Denis
