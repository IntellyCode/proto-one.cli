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

**Status:** decided by the orchestrator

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
