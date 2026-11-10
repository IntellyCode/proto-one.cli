# Round 3 plan

The contract-level plan for round 3, shaped with Denis. Sources: the vision in
`.claude/memory/project-jarvis-round3.md`, the six round-3 notes in `research/notes/`
(`architecture_map.md`, `people.md`, `speaker_identity.md`, `ui_round3.md`, `expressive_tts.md`,
`narration_tempo.md`), D-050 to D-062, Denis's review of 2026-11-10, an independent review of
this plan, and the code as read on 2026-11-10. Where a note and the code differ, the plan follows
the code; section 7 lists each difference.

## 1. Generating principle

**Jarvis hears the people in the room as distinct voices, decides like a person whether it is
spoken to, answers at the moment a person would, and says truthfully what it is doing.** Code
measures time, voices and pauses and passes them on as signals; the mind (Claude) decides what is
meant, whether it is addressed and what to say; the voice (Haiku) words it; every threshold comes
from logged data; model output reaches the speaker whole, and caps exist only as runaway guards.

| Goal | Work in this round | Packages |
|---|---|---|
| Natural conversation | The first line drafts at the first pause and is ready at commit; end of turn runs on Smart Turn, prosody and punctuation with learned weights and fitted thresholds; asides fill the silence after the first line; the Pocket TTS voice speaks every line as it is | A1, A4, A7, B1 |
| People as individuals | A voice gallery per person and per guest names each speech segment; conversation tracks map to people one to one; introductions enrol a voice through the mind; every line carries its speaker; memory and aliases carry the person; privacy follows the paradigm's rules; corrections teach the galleries and bands | A3, B2, C1, C3, C4, D4 |
| Honest state | Readiness per system at startup and shutdown; input opens with the mind and voice sessions; THINKING and SPEAKING read from the reply and from audio reaching the device; one status bar on every page | A2, A5, B3, D2 |
| Learned from data | Word lists leave end of turn; the calibrator fits every threshold it uses; the mind decides address through its nothing token; the wake reads punctuation, the same in every language; consolidation chooses the core memory set within one token budget | A1, C1, C2, D1 |

## 2. Target architecture

### 2.1 The component tree after round 3

Each line names a component, its single purpose, and what round 3 adds, splits or removes.
`bus`, `character`, `heartbeat`, `lessons`, `vision`, `wiki` and `workers` keep their purpose;
their prompts follow the paradigm (C5).

- **`signals/` `Signals`** (new): the paradigm's line format for every prompt, context builder
  and model reply.
  - `SignalRenderer`: renders `SignalLine` records into `[tag]: text` prompt text.
  - `SignalParser`: parses prompt text and stored history back into `SignalLine` records.
  - `ReplyReader`: the one reader of a voice or mind reply. In order: it recognises
    `<|nothing|>`; removes markdown; removes humour tags into `HumourType`s; then, as the last
    step, appends `.` to text that ends without closing punctuation. It returns text and humour
    types. `voice/text_cleaning.py` merges into it.
- **`personality/` `Personality`**: `PromptLibrary` builds each agent's system prompt from
  `config/prompts/PARADIGM.md` (the common part, plus the voice part or the mind part) followed
  by the agent's own prompt; `config/prompts/glossary.md` and its term check leave.
- **`app/` `JarvisApp`**: builds the components and runs them for the life of the process.
  - `Startup` (new, split from `JarvisApp.run`): runs the registered load steps in order,
    publishes `SystemStatusChanged` for each, and opens the microphone, speech output and input
    once the mind and voice sessions report `ready`. A component joins the list by registering a
    named step (`Startup.register(system, step)`), so a later package adds its system without
    editing the list.
  - `Shutdown` (new, split from the `finally` block): runs the registered close steps in order
    and publishes `SystemStatusChanged` with `closing` and `closed`.
- **`audio/` `SpeechInput`**: turns microphone audio into speech segments and transcripts.
  - `start()` splits into `load()` (Parakeet, VAD) and `open()` (the microphone).
  - Publishes `SpeechSegment` at each VAD stop edge: utterance id, segment id, start and end
    times, and the segment's 16 kHz samples from `UtteranceBuffer`.
  - `NameGate` wakes on the name as a vocative, read from punctuation around `listen.name`:
    "Jarvis," opening a sentence; ", Jarvis" closing one; ", Jarvis," inside one; the name as the
    whole sentence ("Jarvis?", "Jarvis!", "Jarvis."); ", Jarvis?" and ", Jarvis!". While muted,
    everything heard stays on the machine.
  - `Listening` keeps one gate; a vocative `NameHeard` opens it.
- **`people/` `People`** (new): knows who is speaking and who is present.
  - `SpeakerEmbedder`: the local embedding model behind `SpeakerEmbedderPort`, on its own thread;
    measurement E3 chooses the model.
  - `VoiceGallery`: the stored embeddings and centroid of each person and each guest; scores a
    segment as `known`, `tentative` or `unknown` against fitted bands; updates a profile from
    `known` matches.
  - `TrackAssigner`: groups a conversation's segments into anonymous tracks by embedding and
    assigns tracks to people one to one with the Hungarian algorithm, with an unknown column per
    track.
  - `Roster`: the people present, their labels (a name, or `Guest N`), the last speaker, the
    speaker changes, the identity band of each line.
  - `Enrolment`: each separately heard voice holds a temporary `Guest N` label for the
    conversation. It becomes a permanent guest (gallery stored, `Guest N` kept, renamed when the
    name is learned) once it gives a name through `introduce` or holds a conversation with
    Jarvis (a turn the mind answers); a temporary guest is forgotten at conversation end.
    `forget_person` deletes a profile.
  - `GuestRetention`: deletes a permanent guest nobody spoke with for
    `people.guest_retention_days` (30), run by the nightly consolidation.
  - `SpeakerLabeller`: subscribes to `SpeechSegment`, runs the steps above and publishes
    `SpeakerLabelled`, each label carrying its segment timestamps.
  - `IdentityPass` (in `sleep/`, D4): each night, moves corrected segments between galleries and
    refits `T_hi`, `T_lo` and the tie margin from the recorded corrections.
  - With the embedder absent, every segment labels as the owner with band `assumed`, and Jarvis
    runs as today.
- **`turns/` `TurnController`**: follows the conversation's turns and decides the end of turn.
  - `EndOfTurnPolicy` fuses Smart Turn with the prosodic and length features and a fixed set of
    closing punctuation marks (trailing comma, full stop, question mark, exclamation mark,
    ellipsis), held as constants in code, the same across European languages. The calibrator
    learns every weight from the logged pauses, so a cue without predictive value fades to a near-zero
    weight, and fits every threshold, `lo` and `hi` included, under `risk_budget`.
  - `SpeakerRuns` (new): joins the final transcript's word timestamps with the segment labels
    into a `Heard` record: ordered runs of person and text.
  - `UtteranceTracker` asks the voice for a draft at each pause onset and discards it at a
    resume.
  - `CommitSequence` sends every final transcript to both the voice and the mind, takes the draft
    at commit and runs the reply; a turn ends unspoken when the mind answers `<|nothing|>` and
    the voice spoke no first line.
  - Removed: `TokenClassifier`, the word lists of end of turn, the lexical hold, `t_hold_ms`,
    the word-class features and `wh_or_aux_question`, the hold-recall fields of `PauseReplay`.
- **`voice/` `Voice`**: words every spoken line in one Haiku voice.
  - `LineDrafter` (new): drafts the first line on a single-use Haiku session that carries the
    voice's recent `[Said aloud]` lines and the conversation's `[Context]` lines; a draft lives
    only in memory until `CommitSequence` plays it; a `<|nothing|>` draft means only that no first
    line is spoken, and the mind answers as normal.
  - `Voice.opening` returns the draft when the words it was drafted from cover the committed
    words, and words a fresh line when they fall short.
  - `FloorClock` releases the first aside after the opening line once that line's audio ends;
    the floor stays serial, so an answer queues behind a playing aside.
  - `AsideValidator` leaves: code keeps every line the voice returns. What an aside names and what
    it leaves to the answer are positive rules in the paradigm's voice part.
  - Every reply passes through `ReplyReader`.
- **`brain/` `Brain`**: the mind and its context.
  - `ContextAssembler` renders the turn in the paradigm: speech lines per person, `[Context]`
    lines for who is present, speaker changes and identity bands, and the memory tiers of
    section 2.5.
  - `SessionPrompt` carries tier 1 and the tier-3 index, loaded once per session.
  - `JarvisTools` gains `introduce(label, name)` and `forget_person(name)`, both through `People`;
    `mute` and `recall_deep` stay, and recall returns any memory, repeats included.
- **`memory/` `MemoryStore`**: every store, with rows for people.
  - `PersonStore` and `VoiceProfileStore` (new). `PersonStore.names(person_id)` returns the
    person's recorded name, their aliases and the names learned for them.
  - `MemoryIndex` (new): the table of contents of memory, one line per topic or memory cluster.
  - `turns` gains `person_id` and `addressee_id`; `speaker` stays `user` or `assistant`.
  - `memories` gains `speaker_id`, `subject_id`, `visibility` and `core_rank`; `Retriever`
    applies the private-memory rule of section 2.6 to automatic injection.
  - `TranscriptRenderer` writes paradigm lines.
- **`lexicon/` `Lexicon`**: terms are shared; aliases carry the person whose speech produced them;
  the matcher loads shared terms plus the aliases of the people present and reloads on a roster
  change. `lexicon.alias_max_words` stays: it is a matching parameter of the dictionary.
- **`sleep/` `SleepAgent`**: the ingest writes `speaker_id`, `subject_id` and `visibility` on each
  memory; the new `CorePass` in the nightly consolidation ranks the core memories within
  `memory.core_budget_tokens`; the nightly job runs `GuestRetention`.
- **`sdk/` `ClaudeGateway`**: each Jarvis instance has one wiki and one `claude.permissions`
  value. `ClientFactory` opens every session `safe` (read-only tools, `setting_sources=[]`) when
  the value is `safe`, the shipped default; with `auto`, set in a local config, worker sessions
  open with project settings, auto permission mode and write tools, and the mind, the voice and
  every internal pass stay `safe`. `WikiConfinementHook` stays on every read tool.
- **`speech/` `SpeechOutput`**: speaks lines and reports playback.
  - `PocketTtsEngine` synthesises each clause with the current `stuart_bell` voice and settings,
    and its output plays as synthesised.
  - `AudioPlayer` publishes `PlaybackChanged` on the edges where samples first reach the device
    for a reply and where the lanes drain, through `publish_threadsafe`.
- **`ui/` `TerminalUI`**: the brain view.
  - `TerminalUI` keeps choosing the Textual view on a TTY and `LineUI` elsewhere.
  - `StatusBar` (new): two rows docked on every page: state word, glyph, elapsed time, mic level,
    current speaker, flags and date; the second row holds the heard text, the thinking progress
    or the clause.
  - `StatusLine` stays as `LineUI`'s one-line status, with the same state vocabulary and without
    spend.
  - `SystemsList` (new): the startup and shutdown list and the systems strip under the plate.
  - `PlateView` keeps drawing the die plate, with the per-block brightness step of startup.
  - Pages: Brain, Transcript, Work. Work shows what each agent is doing.
  - Every line on every page, the Brain page included, wraps within its widget into a readable
    multi-line block; the transcript shows speaker labels; the live partial holds three rows;
    wider left and right margins and tidier spacing align transcript, partial, input and key
    legend. Text keeps the terminal's font.
  - Removed: the ledger page and every spend display.
- **`config/` `JarvisConfig`**: one model per section; `config/jarvis.yaml` holds every default,
  and an override file fills from it.
  - `words` keeps `filler` (lexicon) and `acknowledgment` (backchannel guard).
  - New: `people`, `memory.core_budget_tokens: 25000`,
    `memory.recall_guard_items`, `claude.permissions`, the `lo` and `hi` grid bounds.
  - Retired: `words.conjunction`, `words.preposition`, `turns.eot.t_hold_ms`, the weights of the
    word-class features and `wh_or_aux_question`, `voice.max_words`, `speech.delivery`,
    `lexicon.evidence_confidence`, the fixed injection counts of section 2.5.
- **`contracts/`**: the records, events and ports of section 2.4.

### 2.2 The prompt paradigm

`config/prompts/PARADIGM.md` is read by every agent. The system prompt says who the agent is and
how it behaves. The user message is structured context to reason about; it names no "user".
Every line has the shape `[tag]: text`, so code renders and parses it through `Signals`. Words
are the signals between the regions of Jarvis's mind: speech said to Jarvis and words its parts
use to convey thinking and intent carry distinct tags.

Human speech: `[Person: Denis]: …` for a recognised person; `[Guest 1]: …` for a voice without a
name yet.

| Tag | Carries | Written by |
|---|---|---|
| `[Context]` | time, people present, speaker changes, identity bands, channel (spoken or typed), perception | `ContextAssembler`, `LineDrafter` |
| `[Said aloud]` | what the voice spoke, in order, interrupted lines marked | `ContextAssembler`, `VoiceSession` |
| `[Thinking]` | an excerpt of the mind's thinking for the voice to voice as an aside | `Voice` |
| `[Intent]` | what the voice is asked to say: the mind's sentence, an opening, an aside, a request for time | `Voice`, `LineDrafter` |
| `[Style]` | the voice's speaking style and taste lines | `VoiceStyle` |
| `[Core]` | tier 1, the always-in memories | `SessionPrompt` |
| `[Index]` | tier 3, the table of contents of memory | `SessionPrompt` |
| `[Memory]` | tier 2 recalls and gists for this turn | `ContextAssembler` |
| `[Task]` | tasks running, finished, delivered and untold | `ContextAssembler` |
| `[Hearing]` | words heard with low confidence | `HearingNotes` |

Sections of `PARADIGM.md`:

- **Common**: the line format, the two families, the tag table, and the privacy rules of
  section 2.6.
- **Voice**: the aside rules as positive statements, and the nothing token `<|nothing|>` for a
  line that stays unsaid; a `<|nothing|>` first line leaves the turn to the mind.
- **Mind**: the mind assumes it may be addressed, returns `<|nothing|>` when the speech is meant
  for someone else, mutes itself with `mute` when the room talks among itself, and reaches deeper
  memory through recall.

Maintenance passes read transcripts in the same lines and return JSON as today, parsed
defensively. Every prompt file and every context builder follows the paradigm.

### 2.3 One multi-person spoken turn, end to end

Denis and a guest are in the room; the gate is open; the guest's voice is new.

1. Denis speaks. `SpeechInput` publishes `SpeechStarted`, partials, and at the VAD stop edge
   `SpeechSegment(U1, S1, audio)`.
2. `SpeakerLabeller` embeds S1 on the `voiceid` thread, `VoiceGallery` scores it `known` for
   Denis, `TrackAssigner` places it on track 1 → Denis, and `SpeakerLabelled(S1, owner, "Denis",
   known)` goes out. The UI shows `Denis` on the live partial.
3. 200 ms of silence: `UtteranceTracker` enters `user_paused` and calls `Voice.draft`.
   `LineDrafter` starts one Haiku query on a single-use session.
4. The guest answers Denis within the pause. `SpeechStarted` in a paused state is a resume: the
   tracker cancels the draft and drops its line, and the pause closes as `user_resumed`. Segment
   S2 is unknown; `Enrolment` gives it the temporary label `Guest 1` for this conversation.
5. Silence again. A new draft starts from both runs, with `[Context]: Present: Denis, Guest 1.
   Speaker changed from Denis to Guest 1.` The draft returns `<|nothing|>`, so no first line is
   spoken. The policy commits.
6. `CommitSequence` flushes the final transcript and sends it to the voice and the mind;
   `SpeakerRuns` builds the `Heard` runs, and `TurnRecorder` writes one user turn per run with
   its `person_id`. The mind reads `[Person: Denis]: …` and `[Guest 1]: …` with the `[Context]`
   lines and returns `<|nothing|>`. Jarvis stays silent and the controller returns to `idle`.
7. Denis says "Jarvis, who wrote that paper?". The draft's words cover the committed words, so
   `Voice.opening` returns it at once; it plays on the bridge lane as the first sound, and
   `VoiceSession` adds it as `[Said aloud]` once it plays.
8. The mind answers. Thinking excerpts reach the voice as `[Thinking]` and become asides after the
   first line's audio ends; each answer sentence reaches it as `[Intent]`, is worded, read by
   `ReplyReader`, synthesised by Pocket TTS and played whole.
9. `PlaybackChanged(playing=True)` switches the status bar from THINKING to SPEAKING; the drained
   lanes switch it back.
10. The assistant turn records `addressee_id = owner`, the person of the run it answers. When
    Denis says "this is my colleague, Varga", the mind calls `introduce("Guest 1", "Varga")`; the
    guest becomes permanent with its gallery stored, and later lines read `[Person: Varga]`.
11. At conversation end a temporary guest that neither gave a name nor held a conversation with
    Jarvis is forgotten. The sleep ingest reads the transcript and writes each memory with
    speaker, subject and visibility; later recall follows section 2.6.

### 2.4 Contracts produced in wave 0

Records (`contracts/records/`): `SignalLine(tag, label | None, text)`; `Reply(text, humour,
delivery, nothing)`; `Person(person_id, name | None, guest_number | None, created_ts,
last_spoken_ts)`; `VoiceProfile(person_id, centroid, embeddings, n_updates, updated_ts)`;
`SpeakerLabel(segment_id, start_ts, end_ts, person_id | None, display, band, score)`;
`SpeakerCorrection(segment_id, start_ts, end_ts, attributed_id, corrected_id, turn_id, ts)`; `Heard(runs:
list[HeardRun])` with `HeardRun(person_id | None, display, band, text, start_ts, end_ts)`;
`Delivery(pause_before_ms, pause_after_ms, temp | None, stretch, lift)`; `SystemStatus(system,
status, detail | None, took_s | None)`. `TurnRecord` gains `person_id` and `addressee_id`, both
optional; `SpokenClause` gains `delivery`. `Delivery`, `SpokenClause.delivery` and the `delivery`
field of `Reply` leave again in wave 3 (C1), after the listening test E8/E9.

Events (`contracts/events/`): `SpeechSegment`, `SpeakerLabelled`, `PlaybackChanged(playing,
utterance_id)`, `SystemStatusChanged(SystemStatus)`.

Ports (`contracts/ports/`): `SpeakerEmbedderPort.embed(samples) -> vector`, `PeoplePort` (`roster`,
`introduce`, `forget_person`, `labels(utterance_id)`). `SpeechInputPort` gains `load` and `open`.
`VoicePort` gains `draft` and `discard_draft`.

Literals: `SignalTag` holds the tags of section 2.2; `HoldReason` becomes `low_p_end`;
`TokenClass` leaves; `IdentityBand` is `known | tentative | unknown | assumed`; `SystemPhase` and
`PermissionMode` are added; `SystemName` is a plain string so components register their own.

### 2.5 Memory tiers for the mind

| Tier | Contents | Where it enters | Rule |
|---|---|---|---|
| 1 Core | conduct and safety rules, style, standing promises, open threads, important recent facts, in that order of importance | `[Core]` in the session prompt, once per session | `CorePass` ranks within `memory.core_budget_tokens` (25000); learned style ("be briefer") reaches this tier through consolidation |
| 2 Matched | memories similar to the turn | `[Memory]` per turn | cosine at or above `past_min_cosine` (0.68); each memory enters once per session until a handover; `memory.recall_guard_items` is a runaway guard at ten times the largest per-turn count measured on the logged turns |
| 3 Index | one line per topic or memory cluster | `[Index]` in the session prompt | built by `MemoryIndex` from the stored memories |
| 4 Archive | archived memories outside the index | `recall_deep` | reached on request |

The recall tool fetches any memory, repeats included. Tier 1 replaces the fixed counts
(`lessons.max_injected` 12, `lessons.max_injected_tokens` 700, the style and candidate counts).
Workers keep their present context: `worker.md`, where Jarvis lives, the voice and taste lines,
task-scoped lessons and task recall.

### 2.6 Privacy

The paradigm's common part states the rules: Jarvis raises a person's private memories only when
that person asks; when someone else asks, Jarvis checks with the person the memory is about, and
only that person's own voice-identified confirmation counts. A line counts as voice-identified
when its identity band is `known`. A `tentative`, `unknown` or `assumed` band confirms nothing,
so with the embedder absent or a speaker unidentified, a private memory stays with its subject.

Code keeps a safety net in `Retriever`'s automatic injection (tiers 1 and 2): a private memory
enters the mind's prompt when its subject is present with a `known` band, or when the turn names
its subject. A turn names a subject when its words contain one of `PersonStore.names(subject_id)`
(the recorded name, the person's aliases, the names learned for them), compared after the
lexicon matcher's normalisation. Partial names and guest labels count only when the person store
holds them as that person's names.

## 3. Invariants and preserved behaviour

### 3.1 Invariants

1. With one person present, every segment labels as the owner and the conversation behaves as it
   does today; the mind answers each turn and returns nothing where it does today.
2. Every word Jarvis speaks is generated, and model output plays whole: code applies no length
   limit and no trimming to what the mind or the voice returns. Every cap, count and size bound
   on model input or output is a runaway guard sized at ten times or more the measured use
   (D-040); `excerpt_chars` trims the mind's thinking before it reaches the voice and is sized
   the same way.
3. A discarded draft reaches no record: the turn log, the voice's history, the long-lived voice
   session, the mind's context and the transcript hold only lines that played.
4. The mind decides what is meant, whether it is addressed and what to say, introductions
   included; every final transcript reaches both the voice and the mind; the voice words lines,
   and its `<|nothing|>` leaves only the first line unsaid; code supplies timing, evidence and
   thresholds as signals.
5. While muted, everything heard stays on the machine; the wake is code alone, on the vocative
   punctuation around `listen.name`, the same rule in every language.
6. Every prompt and context builder writes paradigm lines through `Signals`, and every model reply
   passes through `ReplyReader`.
7. Jarvis accepts typed and spoken input only after the mind and voice sessions each report
   `ready`, `usage_paused` or `failed`; with a usage pause or a failure the UI says so, and a
   turn meets the usage-pause or connection-trouble line.
8. SPEAKING shows only while samples reach the audio device; THINKING shows from commit until the
   first samples and between lines of an open reply.
9. Turn timing lives in code and config, fitted from logged pauses; prompts carry no timing.
10. The calibration file stores what the calibrator fits; the config supplies every other value,
    and a value missing from the file comes from the config.
11. Every schema change runs through the migrator with its verified snapshot (D-027); every store
    reads back what it writes.
12. Voice profiles live under `data/`, stay on this machine, and `forget_person` deletes them.
13. Private memories follow section 2.6.
14. Each instance has one wiki and one `claude.permissions` value. `safe`, the shipped default,
    keeps every session read-only, so an install such as a second user's stays read-only. `auto`, set in a
    local config, opens workers with project settings, auto permission mode and write tools; the
    mind, the voice and every internal pass stay `safe`; MCP servers and claude.ai connectors stay
    off in both. The SDK session invariants of `CLAUDE.md` hold for every session, the new
    `LineDrafter` session included.
15. The local models, the speaker embedder included, stay within the 6 GB ceiling.

### 3.2 Preserved behaviour

- Half-duplex input while Jarvis plays (D-009), barge-in through `StopRequested`, the backchannel
  guard and its acknowledgment words.
- Smart Turn scoring every 400 ms on the last 8 s; pause records and pause audio, under a new
  `rule_version`.
- The muted path's segment-gated Parakeet search (D-049), the idle close after 300 s, the M key,
  the `mute` tool.
- The opening line as the turn's first sound, the full spoken record (D-058, D-062), every turn
  reaching the mind (D-060), the rolling handovers (D-039), the Sonnet mind (D-062).
- The serial floor: an answer queues behind a playing aside.
- Connection-trouble and usage-pause lines (D-052), worker proposals delivered in silence, the
  heartbeat and the maintenance tiers.
- Text mode: a typed turn belongs to the owner.
- The lexicon's activation rules (D-051), with the owner's aliases under `person_id = 'owner'`.
- The workers' context.

## 4. Work packages

Each brief names the files the agent owns, the contracts it consumes and produces, the safety
rules of `CLAUDE.md`, the gate and a report limit of 300 words. Every implementer loads
`coding-skill`; file changes go through Read, Edit and Write. The coding skill's stop condition
travels verbatim in every brief; a stop in one package stops that package alone, except in wave
0, where a stop holds every later wave. Tests move with the code: each new class gets
`tests/<package>/test_<file>.py`, each removed class takes its tests with it.

**Ownership rules.** Within a wave, every file has one owner. Each wave closes with its wiring
package, which runs after the wave's other packages and owns `app/{jarvis_app, startup,
shutdown}.py`, `turns/turn_controller.py`, `brain/brain.py`, `cli.py`, `config/jarvis.yaml`,
`config/*_config.py` and `tests/config/**` for that wave. A package that adds, removes or
re-signs a class the app constructs states the wiring change in its report, and the wiring
package makes it. A config key retires in the wave after its last reader leaves, through that
wave's wiring package. Each package's gate is `uv run ruff check src tests` clean and its own
package tests green; the full `uv run pytest -q` gate and a live run in a pseudo-terminal close
each wave, after its wiring package. A component's `__init__.py` belongs to the package that
owns the component's composing class.

### Wave 0

**W0 Contracts and the paradigm** (Opus). Purpose: every record, event, port and literal of
section 2.4, the paradigm file and its codec. Owns `src/jarvis/contracts/**`,
`src/jarvis/signals/**` (new), `config/prompts/PARADIGM.md` (new),
`personality/prompt_library.py`, deletes `config/prompts/glossary.md`, and their tests. Produces
section 2.4, section 2.2 as `PARADIGM.md`, `SignalRenderer`, `SignalParser`, `ReplyReader` with
the order of section 2.1, and `PromptLibrary` assembling the common part, the voice or mind part
and the role prompt. Gate: round-trip tests of renderer and parser over every tag; `ReplyReader`
tests on the order (tags removed before the closing period, `{lift}` giving `?`); every prompt
loads; the literal changes land as aliases that wave 1 removes.

**W0C Config for the round** (Sonnet). Purpose: every new key of the round in place before the
packages that read it. Owns `config/jarvis.yaml`, `config/*_config.py`, `config/jarvis_config.py`
and `tests/config/**`. Produces the new keys of section 2.1 with starting values: `people` (bands
`T_hi 0.70`, `T_lo 0.55`, tie margin 0.03, `guest_retention_days 30`), `speech.delivery`,
`memory.core_budget_tokens 25000`, `memory.recall_guard_items`, `claude.permissions: safe`, the
`lo` and `hi` grid bounds; `turns.eot.lo 0.3` and `hi 0.9`, Denis's
starting values ("slightly longer, like before"), which the calibrator fits from then on; the
narration values `aside_gap_s 0.5`, `min_gap_s 1.0`, `excerpt_words 3`, `wait_after_s 8.0` from
`narration_tempo.md`; `max_asides 30`, a runaway guard at ten times the largest request count of
Tempo's simulation; the removal of the unread `lexicon.evidence_confidence`. It adds a test that
every model field has a value in `config/jarvis.yaml` and that an override missing any key loads.
Gate: the config tests green.

### Wave 1

**A1 End of turn without word lists** (Opus). Purpose: end of turn from Smart Turn, prosody and
punctuation, with every weight learned and every threshold fitted. Owns
`turns/{end_of_turn_policy, feature_extractor, turn_features, turn_calibrator,
turn_calibration, pause_sample, pause_replay, pause_judge, eot_verdict}.py`, deletes
`turns/token_classifier.py`, and their tests. Produces: a policy whose features are `p_audio`,
one indicator per closing mark of the code constant `CLOSING_MARKS` (trailing comma, full stop,
question mark, exclamation mark, ellipsis), `n_words`, `utterance_s`, `short_utterance`,
`pitch_slope_st_s`, `rms_drop_db`, `final_word_ratio`, `rate_ratio`; a calibrator that learns
every weight and grids `lo` and `hi` beside the `t_*` bounds; a `PauseReplay` comparison of Smart
Turn alone against Smart Turn plus punctuation;
a calibration file carrying its `rule_version` and feature names, loaded when they match the
running policy, with missing weights and thresholds filled from config and unknown names
dropped; `rule_version: eot-3`. The stored `eot-2` calibration then gives way to the config's
`lo 0.3`, `hi 0.9` until the first fit. Wiring: `FeatureExtractor` without `TokenClassifier`.
Gate: the E1 replay report attached.

**A2 Playback edges** (Sonnet). Purpose: the device-level truth of speaking. Owns
`speech/audio_player.py`, `speech/speech_output.py`, `speech/text_speech_output.py`, their tests.
Produces `PlaybackChanged` edges and one log line per clause start and end with its utterance id.
Gate: a synthetic-callback test shows the event fires on the first non-zero samples and on drain,
and stays quiet during a synthesis gap.

**A3 People storage** (Opus). Purpose: persons, profiles and person attributes on turns and
memories. Owns `memory/{schema.sql, migrator, person_store, voice_profile_store, turn_log,
memory_repository, retriever, transcript_renderer, memory_store}.py`, their tests and
`tests/memory/round_*_schema.sql`. Produces the schema of section 2.1 (`turns.person_id`,
`turns.addressee_id`, `memories.speaker_id`, `subject_id`, `visibility`, `core_rank`, `persons`
with guest numbers, `voice_profiles`), `PersonStore.names`, the safety net of section 2.6 in
`Retriever`'s injection path, the owner seeded as person `owner` (named by D5), and
`TranscriptRenderer` writing paradigm lines. Existing rows migrate as the owner's, `visibility =
shared`. Gate: the migrator test on a copy of the round-2 schema, read-back on every new column,
tests of the naming rule with a partial name and a guest label.

**A4 Narration gate** (Sonnet). Purpose: asides fill the silence after the first line. Owns
`voice/{floor_clock, aside_gate}.py`, the release call in `Voice.speak` in `voice/voice.py`,
their tests. Consumes W0C's values. Produces: the first aside after an opening line releases when
the line's audio ends; the opening line counts as the last line for `min_gap_s`. The floor stays
serial; E10 measures a cut rule and informs a later change. `excerpt_chars` is a runaway guard:
A4 measures the largest unread thinking window over the 50 logged turns of `narration_tempo.md`
and reports the value at ten times it for the wave's wiring package. Gate: a `FloorClock` test
with an opener present, and the Tempo simulation rerun on the new values with its numbers in the
report.

**A5 Startup, shutdown and wave-1 wiring** (Opus). Purpose: ordered, reported start and stop
with gated input, and the wave's wiring. Owns the wiring files of the ownership rules,
`audio/speech_input.py` (`load` and `open` only), `brain/responder.py` (start reports `ready`,
`failed` or `usage_paused`), `voice/voice_session.py` (start report only), their tests. Produces
`Startup.register` and `Shutdown.register`; `SystemStatusChanged` for the systems that exist in
wave 1 (database, vad, smart_turn, parakeet, pocket_tts, the memory text embedder, mind, voice,
heartbeat) and each shutdown step; the microphone, speech output and `UserTextSubmitted` handling
opening on mind and voice `ready`; the app's spend feed to the UI removed; the wiring changes of
A1, A2, A3 and A6. Live gate: a pseudo-terminal run whose log shows the readiness events in
order, a typed line before `ready` waiting for it, and one `PlaybackChanged` edge pair.

**A6 Auto mode for workers** (Opus; five independent verifiers check it, the one package that
needs them). Purpose: an instance set to `auto` gives its workers project settings and write
tools, while every other session stays `safe`. Owns `sdk/client_factory.py`, its tests. Consumes
W0C's `claude.permissions`. With `safe`, every session opens as now (`setting_sources=[]`,
`permission_mode="dontAsk"`, the four mutating tools blocked). With `auto`, worker sessions open
with `setting_sources=["project"]`, `permission_mode="auto"` and the mutating tools available;
the mind, the voice and every internal pass keep `safe`. In both modes `strict_mcp_config=True`,
`ENABLE_CLAUDEAI_MCP_SERVERS=false` and `WikiConfinementHook` on every read tool hold. Gate: tests
per role and mode over the built options, showing MCP servers and connectors absent in both; the
five verifiers' verdicts.

**A7 Draft probe** (Sonnet). Purpose: measurement E2 before B1. Owns `tools/draft_probe.py` (new)
and `research/notes/line_draft.md` (new). Produces E2's latency table (single-use session from
connect to reply against a pre-connected spare, 20 drafts each) and the cover fraction over the
stored pause tokens. Gate: the note with its command and numbers.

### Wave 2

**B1 First line at the first pause** (Opus). Purpose: the first line is ready at commit. Owns
`voice/line_drafter.py` (new), `voice/voice.py`, `voice/prompt_rendering.py`, deletes
`voice/text_cleaning.py` and whatever remains of `voice/aside_validator.py`, owns `turns/{utterance_tracker,
commit_sequence}.py`, their tests. Consumes W0's `ReplyReader` and `VoicePort.draft`, A7's E2
note. Produces: a draft per pause onset on the session shape E2 chose, cancelled and dropped at
resume; at commit the draft plays when its source words cover the committed words, and a fresh
opening is worded when they fall short; a `<|nothing|>` draft leaves the opening unsaid and the
mind's answer runs as normal; the
played line enters the voice history after it plays; every reply read by `ReplyReader` and kept
whole; the voice prompts in the paradigm, the hard-coded "Denis"
in `answer_prompt` replaced by the speaker's label. Gate: tests prove a discarded draft reaches
neither the voice's history, nor the voice session's queries, nor `TurnLog`.

**B2 The people component** (Opus). Purpose: label every speech segment with a person or a
guest. Owns `people/**` (new), `audio/speech_input.py` (`SpeechSegment` publishing),
`audio/utterance_buffer.py`, their tests. Consumes A3 stores, W0 ports. Produces
`SpeakerLabelled` per segment, `Roster`, `Enrolment` with guests and `introduce`,
`forget_person`, `GuestRetention`, the Hungarian assignment of tracks through
`scipy.optimize.linear_sum_assignment`, the bands and update rules of `speaker_identity.md`
section 3 with values from config, the `assumed` band from the owner-only embedder, and each
label's segment timestamps. The real `SpeakerEmbedder` adapter (CAM++ through sherpa-onnx) lands
after E3, which runs once B5 has wired the wave. Gate: tests with synthetic embeddings cover two
tracks assigned to two different people, a tentative band that updates nothing, a temporary guest
forgotten at conversation end, a guest made permanent by a name and by a conversation with
Jarvis and then renamed, retention of permanent guests after 30 days, and deletion.

**B3 Honest state in the UI** (Opus). Purpose: one status vocabulary on every page, startup and
shutdown visible. Owns `ui/{jarvis_tui, brain_state, brain_reducer, ui_sources, status_bar
(new), systems_list (new), status_line, line_ui, terminal_ui, plate_view, die_plate,
die_captions}.py`, their tests. Consumes A2, A5. Produces the state table of `ui_round3.md` 4.1
(LOADING, LISTENING, HEARING, HOLDING, THINKING, SPEAKING, MUTED, CLOSING) in `StatusBar` and in
`StatusLine`, both without spend; the startup list and systems strip built from the registered
systems; the shutdown list; the plate's brightness step; the input placeholder while loading;
`user_thinking` displayed as HOLDING. Gate: `tools/tui_harness.py` screenshots of startup,
thinking, speaking and closing; the perf test within its round-2 budget.

**B5 Wave-2 wiring** (Opus). Owns the wiring files. Produces: `People` and `SpeakerLabeller`
built and run, the speaker embedder registered with `Startup`; `LineDrafter` built into `Voice`
through `Brain`; the tracker's draft call connected through `TurnController`; the validator's
construction removed; `UiSources.playing` and `systems`; the retirement of `words.conjunction`,
`words.preposition`, `turns.eot.t_hold_ms` and the word-feature weights; `excerpt_chars` at A4's
measured guard value. Live gate: a pseudo-terminal run whose log and database show a discarded
draft absent from the turn log, a played draft as the first sound, a labelled segment and the
`speaker_embedder` readiness event.

### Wave 3

**C1 The paradigm and speaker roles on the live path** (Opus). Purpose: every line the mind and
the voice read carries its speaker or its signal tag. Owns `turns/{speaker_runs (new),
turn_recorder, commit_sequence}.py`, `brain/{context_assembler, responder, jarvis_tools,
hearing_notes}.py`, `voice/{voice_session, voice, voice_style}.py`,
`config/prompts/{responder, voice, handover_summary, PARADIGM}.md`, `signals/reply_reader.py`,
`contracts/records/{delivery, spoken_clause, reply}.py`, `speech/{pocket_tts_engine,
speech_output}.py` (delivery removal only), their tests. Consumes B1, B2, A3, W0.
Produces `Heard` runs, one user turn per run with `person_id`, `[Context]` lines for presence,
speaker changes and identity bands, the turn in paradigm lines for the mind and the voice, the
voice history as `[Said aloud]` lines, `introduce` and `forget_person`, `addressee_id` on
assistant turns, a turn whose opening and answer are both nothing ending unspoken. C1 rewrites
`PARADIGM.md` and its own prompts so every rule is a positive statement of what to do, and adds
the aside rules to the voice part as positive statements: what an aside names (what the mind is
weighing, in its own words) and what it leaves to the answer (numbers, names, conclusions). After
E8 and E9, C1 removes the delivery tags from `PARADIGM.md` and the voice prompt, the `Delivery`
record and `SpokenClause.delivery`, the delivery step of `ReplyReader`, and any reader of
`Delivery` in `speech/`; the wiring package retires `speech.delivery`. Gate:
a text-mode live test (`-m sdk`) with two scripted speakers shows paradigm lines in the mind's
prompt file under `data/run/prompts/`, names in the turn rows, and `<|nothing|>` on an exchange
between the two speakers.

**C2 The vocative wake** (Sonnet). Purpose: wake while muted on the name spoken to Jarvis. Owns
`audio/{name_gate, muted_name_search, listening}.py`, their tests. Produces the punctuation rule
of section 2.1 over Parakeet's punctuated tokens for the configured name. Gate: tests over each
rule form and its mentions ("I told Max about Jarvis"); E6's numbers in the report.

**C3 Per-person aliases** (Sonnet). Purpose: each person's mishearings correct that person's
speech. Owns `lexicon/**`, `config/prompts/lexicon_curate.md`, their tests. Consumes A3, B2
`Roster`. Produces aliases written under the speaker's `person_id`, shared terms under `shared`
(migrated from the owner's term rows at lexicon start), a matcher snapshot of shared terms plus
the present people's aliases, reloaded on a roster change, the curator prompt in the paradigm.
Gate: a test where a guest's alias corrects only while the guest is present.

**C4 Per-person memory writes** (Opus). Purpose: memories know who said them, whom they concern
and who may hear them. Owns `sleep/{sleep_agent, marker_resolver, maintenance_jobs}.py`,
`config/prompts/{sleep_ingest, sleep_daily, sleep_ops}.md`, `lessons/capture_pass.py` and
`config/prompts/lessons_capture.md`, their tests. Consumes A3, B2, C1's transcripts. Produces
`speaker_id`, `subject_id` and `visibility` on every ingested memory (private for personal
statements, shared for work and wiki topics), lessons from the owner's turns, the nightly
`GuestRetention` job, the prompts in the paradigm. Gate: a sleep test on a two-person transcript,
with a colleague's opinion stored with the colleague as speaker and subject.

**C5 The paradigm across the internal passes** (Sonnet). Purpose: every remaining prompt and its
builder follow the paradigm. Owns the remaining files of `config/prompts/` (personality, probe,
heartbeat, worker, escalation, gist, sentence check) and the code that renders their user
messages in `character/`, `heartbeat/`, `workers/` and `sleep/{gist_*, sentence_check}.py`, their
tests. Workers keep the contents of their context; only its form changes. C5 rewrites every one
of its prompts so each rule is a positive statement of what to do, and adds
`tests/personality/test_prompt_phrasing.py`: it scans every file of `config/prompts/` for negated
rule phrasing (`never`, `don't`, `do not`, `avoid`, `not`) and fails on each hit outside a list of
reviewed lines kept in the test, so a new negation reaches review. Gate: every prompt file loads
through `PromptLibrary`, the phrasing test passes over all prompts after C1 and C5, and the live
`sdk` tests of these packages pass.

**C6 Wave-3 wiring** (Opus). Owns the wiring files. Produces: `SpeakerRuns` in the commit path
through `TurnController`; `People` passed to `JarvisTools` and to `Lexicon` for roster reloads;
the wake rule connected to `Listening`; the retirement of `voice.max_words` and of the
`speech.delivery` section with its config model. Live gate: a
pseudo-terminal run whose log and database show a named turn, a silent turn between two
speakers, and a vocative wake while muted.

### Wave 4

**D1 Memory tiers for the mind** (Opus). Purpose: the mind holds its core, finds the rest, and
knows what it can recall. Owns `memory/memory_index.py` (new), `sleep/core_pass.py` (new),
`brain/{session_prompt, context_assembler}.py`, `memory/retriever.py`, the readers of the fixed
injection counts in `lessons/` and `personality/`, their tests. Produces section 2.5: `CorePass`
ranking within `memory.core_budget_tokens`, `MemoryIndex`, tier 1 and the index in the session
prompt, tier 2 injected once per session until a handover under `memory.recall_guard_items`, the
recall tool returning any memory; the measured largest per-turn tier-2 count for the guard value.
Gate: a session test showing tier 1 loaded once and a tier-2 memory injected once; E7's numbers in
the report.

**D2 Pages, transcript and labels** (Sonnet). Purpose: three pages and a readable speaker
transcript. Owns `ui/{transcript_view, transcript_printer, work_view (new), agents_view,
memory_view, pulse_view, self_view, ledger_view}.py`, their tests. Produces Brain, Transcript and
Work (what each agent is doing, recalled memory, heartbeat ticks, maintenance passes), the ledger
view deleted, wrapping of every long line into a multi-line block, the labelled transcript, the
three-row partial, the wider margins and the bottom spacer of `ui_round3.md` 4.6-4.7; the page
list change for the wiring package. Gate: TUI harness screenshots with two speakers and a long
line on every page.

**D4 Speaker identity learned from use** (Opus). Purpose: the voice galleries and bands improve
from the corrections people make. Owns `people/**`, `sleep/identity_pass.py` (new),
`memory/speaker_correction_store.py` (new) with its table in `memory/schema.sql` and
`memory/migrator.py`, `brain/jarvis_tools.py`, their tests. Consumes B2's labels and their
segment timestamps. Produces: a `correct_speaker(said_by, turn)` tool the mind calls when a
person corrects an attribution ("that was me, Angela", "I'm not Denis"), recording the segment,
its timestamps, the attributed person and the corrected one; `IdentityPass`, called by the
nightly consolidation, which moves each misattributed segment's embedding to the right gallery,
recomputes the centroids, and refits `T_hi`, `T_lo` and the tie margin from the scores of
confirmed and corrected labels, starting from the values of `speaker_identity.md`. Gate: tests on
synthetic corrections showing a segment moved between galleries, a centroid recomputed, and bands
that separate synthetic same- and different-speaker scores after the refit.

**D5 The owner learned, not configured** (Opus). Purpose: Jarvis learns its owner's name and
voice from the first conversation. Owns `people/owner_name.py` (new), the owner migration in
`memory/migrator.py` and `memory/person_store.py`, `personality/prompt_library.py`, every module
outside D1, D3 and D4's files that reads `config.owner.name` (about 20, listed in
`architecture_map.md` 2.1: sleep, lessons, lexicon, character, personality, voice, sdk), their
tests. Produces: the owner as person `owner` from first start, its name empty until learned;
`OwnerName`, the one source of the owner's name, read from `PersonStore` at each use, with a
neutral label ("the owner") until the name is known; every reader and the `{owner}` placeholder
of `PromptLibrary` rendering through `OwnerName`; a `[Context]` line "The owner's name is
unknown" while it is empty, and a positive rule in the mind's prompt to ask for the name in that
case; the answer and the voice that gave it become the owner's name and first voice profile
through `introduce` and owner enrolment; a one-time migration that gives an unnamed owner the
name of `owner.name` read from the raw YAML of `config/local.yaml` or `config/jarvis.yaml` when
present. D1 and D4 read the owner's name through `OwnerName` in the files they own. Gate: a
fresh-data harness run where Jarvis asks the name, learns it, and uses it on the next turn and
after a restart; tests of the migration with and without the old key; prompts rendered before
and after the name is known.

**D3 Wave-4 wiring** (Opus). Owns the wiring files and, for this wave, `ui/jarvis_tui.py` and
`sleep/maintenance_jobs.py`. Produces: `CorePass` and `IdentityPass` in the nightly jobs;
`MemoryIndex` into `SessionPrompt` through `Brain`; `OwnerName` passed to every component in place
of `config.owner.name`, the owner migration run at startup before the first session opens; the
three-page list; `memory.recall_guard_items` at D1's measured value. Live gate: a pseudo-terminal
run showing tier 1 in the session prompt file, the owner's name from `PersonStore` in the
prompts, the three pages, and wrapped lines.

**Z1 Retired keys** (Sonnet). Owns the config files after wave 4. Retires `lessons.max_injected`,
`lessons.max_injected_tokens` and the other fixed counts whose readers D1 removed, and the
`owner` key with its config model; it removes `owner` from `config/local.yaml` once
`data/jarvis.db` shows the owner person named. Gate: the config tests green.

### After the waves

The orchestrator checks every report (ruff, pytest, the diff against this plan); five independent
verifiers review A6; fixes go to the owning agent. Then Denis's hands-on test.
`docs/ARCHITECTURE.md`, `docs/CODEBASE.md` and the decisions of section 6 enter the docs after
Denis approves this plan.

## 5. Measurements that gate decisions

Every measurement writes its command and numbers to `research/notes/`. "Approval" names what
Denis approves before it runs; a measurement that installs or runs third-party code waits for his
yes.

| Id | Measurement | Decides | Approval before it runs |
|---|---|---|---|
| E1 | Word-cue replay: `PauseReplay` over the 166 stored pauses with and without the word features, false-commit rate and median required silence; then about 50 real ends of Denis's normal use under `eot-3`, comparing Smart Turn alone against Smart Turn plus punctuation, with the result recorded | Whether removal holds the false-commit rate within `risk_budget`; the learned punctuation weights; the fitted `lo`, `hi` and `t_*`; whether `risk_budget` moves from 0.05 | Replay: none. The 50 ends: Denis's ordinary use |
| E2 | Draft latency and cover (A7, wave 1) | The `LineDrafter` session shape and the cover rule | None (Claude SDK and Jarvis code) |
| E3 | Sonar M1: time and peak RSS of CAM++ (sherpa-onnx), WeSpeaker ResNet34-LM and SpeechBrain ECAPA on 1, 2, 3, 5 s clips | The embedding model | Approved: installing `sherpa-onnx` and the CAM++ model; runs after B5 |
| E4 | Replaced by learning from use (D4): corrections recorded with their timestamps refit `T_hi`, `T_lo` and the tie margin nightly and move misattributed segments; the corrections also give the fraction of segments that hold two voices | The bands, gallery contents, whether a diarizer is needed | None beyond E3 |
| E5 | Sonar M4, M5, M7: Nemotron and Sortformer in mlx-audio on two- and three-person recordings | Adoption of a diarizer | Only when the corrections show mixed segments; installing mlx-audio models |
| E6 | Parakeet's punctuation around the name: 30 sentences that address Jarvis and 30 that mention it, from Denis and a second voice, in English and in a second language, through the muted path; precision and recall per rule form, false wakes per hour | Whether the vocative rule ships as written | Recording sessions with Denis and a second voice |
| E7 | Tier-1 size: the tokens of the core set `CorePass` selects on `data/jarvis.db`, and the mind's first-token time with it | Whether 25000 tokens holds the core | None |
| E8 | Done. Listening test (Timbre M2, M5, M6): Pocket TTS temperature, `frames_after_eos`, spliced pauses and punctuation shaping | Result: no audible difference; Jarvis keeps the current Pocket TTS voice unchanged | Done |
| E9 | Done. Time-stretch (Timbre M3): rubberband R2 and R3, librosa | Result: stretched speech sounds artificial; TTS output stays unedited | Done |
| E10 | Tempo open items: clause-level silences in 20 real turns from A2's log lines; summary cadence in mind turns with tools; an answer cutting a playing aside against queueing behind it | The aside values; a cut rule for a later change | Denis's ordinary use; SDK only |
| E11 | Frame time of the plate with the per-block brightness step at 15 fps | The startup animation of B3 | None |
| E12 | Address accuracy of the nothing tokens: after C1, every multi-person turn logs the `[Context]` lines the mind received, the voice's draft outcome and the mind's reply or `<|nothing|>`; Denis labels a sample of 50 turns as addressed to Jarvis or to someone else | Precision and recall of the mind's and the voice's address decisions, and whether the evidence lines carry enough | Multi-person sessions with the participants' consent; Denis's labelling time |

## 6. Decisions

### Resolved by Denis on 2026-11-10

- **F1 The mind's model.** Sonnet stays the mind. Code places no limit on model output; the
  opening line's length is learned style that reaches tier 1 through consolidation.
- **F2 Pages.** Brain, Transcript, Work. The ledger and every spend display leave. Every line
  wraps into a readable block; the margins widen; the Work page shows what each agent is doing;
  the live partial keeps three rows.
- **F3 Guests.** Each separately heard voice holds a temporary `Guest N` label for the
  conversation. It becomes a permanent guest (gallery stored, renamed when the name is learned)
  once it gives a name or holds a conversation with Jarvis; a voice that does neither is
  forgotten at conversation end. The nightly consolidation deletes a permanent guest nobody spoke with for 30 days.
- **F4 Privacy.** Section 2.6.
- **F5 Speech.** Pocket TTS unchanged: E8 and E9 found no audible gain from its knobs and an
  artificial sound from time-stretch, so the TTS output plays unedited. A better expressive engine
  waits in the backlog.
- **F6 Hungarian assignment.** Per conversation, voice tracks to people.
- **F7 and F8 Address.** Every final transcript goes to both the voice and the mind. The mind
  decides address through `<|nothing|>` and re-mutes itself with `mute`; the voice's
  `<|nothing|>` means only that no first line is spoken. While muted, the wake is code alone on
  vocative punctuation, and everything heard stays on the machine.
- **F9 Permission mode.** Built this round. Each instance has one wiki and one
  `claude.permissions` value: `safe`, the shipped default, read-only; `auto`, set in a local
  config, for workers only. The mind, the voice and every internal pass stay `safe`; MCP servers
  and claude.ai connectors stay off.
- **F10 Text.** The font stays the terminal's. The UI widens the left and right margins, tidies
  the spacing, and wraps every line on every page, the Brain page included.
- **End of turn.** The word lists leave; the punctuation marks of `CLOSING_MARKS` stay as
  features with learned weights; E1 records Smart Turn alone against Smart Turn plus
  punctuation.
- **F11 Memory tiers.** Section 2.5, with `memory.core_budget_tokens: 25000`.
- **Config tolerance.** As planned: an override missing a key loads from the defaults, and the
  calibration file's missing weights come from config.

Every decision of this plan is resolved.

## 7. Risks and what would stop the plan

Where the notes and the brief differ from the code:

1. The premise that the Sonnet mind rarely thinks is false against Tempo's numbers: both models
   think on most queries (Opus 7 of 8, Sonnet 6 of 7), and 41 of 50 logged Sonnet turns yielded a
   thinking excerpt. The gaps come from the release gate (`voice/voice.py:272`, with the opener
   appended at `:228`) and the opener's length; A4 carries the gate.
2. Config loading already tolerates a missing key in an override file: `JarvisConfig.load` merges
   the override into `config/jarvis.yaml`. The live exposure is the stored calibration: a weight
   missing from `data/turn_calibration.json` raises `KeyError` in `EndOfTurnPolicy.p_end`
   (`turns/end_of_turn_policy.py:42`). W0C and A1 cover both.
3. `config/jarvis.yaml:87-88` hold `lo 0.2` and `hi 0.6`, and so does the stored calibration,
   whose thresholds override the config (`end_of_turn_policy.py:33-35`); the calibrator reads the
   current thresholds at `turn_calibrator.py:73` and carries them into the new file at `:88`. The
   stored weights include `question`, `period`, `filler`, `conjunction`, `preposition` and
   `wh_or_aux_question`. A1's feature-set check retires that file, and the calibrator learns the
   punctuation weights afresh and fits `lo` and `hi` from Denis's starting 0.3 and 0.9.
4. Kin counts twelve prompt files with `{owner}`; the code has twenty of twenty-two. Sonar writes
   the lexicon default as `'denis'`; the schema has `'owner'` (`memory/schema.sql:114`).
5. A discarded draft on the long-lived voice session would stay in that session's conversation
   (`sdk/sdk_session.py:106-119`); B1's single-use session carries invariant 3.
6. `WikiConfinementHook` confines `Read`, `Glob` and `Grep` (`sdk/wiki_confinement_hook.py:15-17`);
   in `auto`, a worker's writes rest on the auto permission mode and the project settings of its
   folder, by Denis's decision.

Risks:

- The voice drafts the opening and the mind writes the answer from the same transcript. When the
  opening plays and the mind returns `<|nothing|>`, Jarvis has spoken one line to a room that was
  talking among itself. Both read the same `[Context]` lines; E12 counts these turns.
- Addressee recognition by a language model alone scores near chance on a multi-party benchmark
  (`people.md` 2.8); E12 measures the mind's nothing token on Denis's real conversations, and a
  reply to speech meant for someone else is the failure mode, with `mute` as its recovery.
- The vocative wake rests on Parakeet's commas; E6 measures them. A false wake costs one mind
  turn that returns `<|nothing|>`.
- Short segments: embedding accuracy falls steeply below 3 s (about 18 % EER at 1 s for ECAPA),
  and family voices score closer than strangers. A private confirmation needs a `known` band; the
  bands start at `speaker_identity.md`'s values and D4 refits them from people's corrections, so
  their accuracy grows with use and depends on people correcting misattributions aloud.
- An `auto` worker writes wherever the auto permission mode admits; the instance's local config
  is the one switch, and the five verifiers check that every other role opens `safe`.
- An utterance stays open across pauses, so one committed turn can hold two speakers; segment
  labels and `SpeakerRuns` carry this. A fast exchange inside one VAD segment needs a diarizer
  (D4's corrections, E5).
- Asides and openings play whole; a long aside delays the answer by its length (E10).
- Tier 1 at 25000 tokens raises every session's first query cost and time (E7).
- The paradigm touches every prompt; the live `sdk` tests and the wave live runs check names, the
  spoken record and the nothing token.
- A1 changes which pauses commit; the replay and the 50 real ends precede Denis's test.
- Migration of `turns` and `memories` on the live database; the migrator's snapshot is the guard.

The plan stops and returns to Denis when: E1 shows the false-commit rate above `risk_budget`
without word features at any fitted threshold; E2 shows a single-use session slower than the
median end-of-turn silence; E6 shows Parakeet's commas too unreliable for the vocative rule; E12
shows the nothing token missing address on a large share of turns; E3 shows CAM++ outside the RAM
ceiling or too slow beside STT (then B2 keeps the owner-only labeller, and C3, C4 and D4 run on the
single-person path); a wave-0 contract proves wrong in wave 1.

## 8. Features adapted, merged or dropped

1. **Addressed or mentioned (BACKLOG 28).** The word-position rule gives way to the mind's
   nothing token with the gate open, and to code-only vocative punctuation
   while muted; the `address` component and its Haiku judge leave the plan.
2. **The glossary.** `PARADIGM.md` and `Signals` carry the shared vocabulary of every agent.
3. **Tag cleaning.** `ReplyReader` reads every tag of a reply in one place; `text_cleaning.py` and
   a separate delivery parser merge into it.
4. **Online diarizer.** Deferred: VAD segments, per-segment embeddings and conversation tracks
   carry identity with one small model; a diarizer enters when the corrections show mixed
   segments.
4a. **Speaker calibration.** A recording session gives way to learning from use: corrections
   refit the bands and move segments between galleries nightly (D4).
5. **Per-person dictionary.** The matcher loads the aliases of everyone present, one snapshot per
   roster.
6. **Config tolerance.** Narrowed to the stored calibration and a completeness test (section 7,
   item 2).
7. **End of turn.** Word lists leave; the closing marks of `CLOSING_MARKS` stay as code
   constants with learned weights, the same across European languages; `lo` and `hi` start at
   Denis's 0.3 and 0.9 and are fitted; `risk_budget` is the one dial.
8. **Holds.** The lexical hold and `t_hold_ms` go; `user_thinking` remains the low-`p_end` hold
   and displays as HOLDING.
9. **Enrolment.** Code gives each new voice a temporary guest label; a name or a conversation
   with Jarvis makes it permanent; the mind recognises an introduction and calls `introduce`.
10. **Output limits.** The aside validator leaves whole, and so does the opener-length
    instruction; code keeps every line a model returns; what an aside names is a positive rule in
    the voice part; length follows learned style; `max_asides` and `excerpt_chars` become runaway guards.
11. **Cut rule.** The serial floor stays this round; E10 informs a later change.
12. **Fixed memory counts.** Tier 1's budget and ranking replace them.
13. **The ledger and spend displays.** Removed from the UI; the budget ledger keeps guarding caps.
14. **Expressive delivery.** Dropped after E8 and E9: the delivery tags, `Delivery` and package
    B4 leave, and the Pocket TTS voice stays as it is; an expressive engine is a backlog item.
15. **Per-person character.** In the backlog; the character passes read named transcripts, and
    the lessons pass reads the owner's turns.
16. **Wiki CLAUDE.md digest for workers (BACKLOG 3).** Dropped: worker prompts carry no CLAUDE.md
    text.
