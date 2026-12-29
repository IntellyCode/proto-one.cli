# Decisions: Speech: Jarvis's voice and what reaches it

- Every word of a reply comes from a `speak` call of System 1 (D-558).
- Model output reaches the speaker whole; prompts shape it (D-067).
- `speaking()`, `audio_started()` and `is_playing()` answer three questions (D-427).

## D-067 Model output reaches the speaker whole; prompts state positive rules
**Status:** accepted, 2026-11-10, Denis.
**Amended by:** D-574.
**Decision:** code keeps every line a model returns; `ReplyReader` only recognises `<|nothing|>`,
strips markdown and `⟨h:…⟩` tags (D-574) and closes unfinished text. Behaviour comes from prompts
written as positive rules; `tests/personality/test_prompt_phrasing.py` lists the reviewed
negations.
**Why:** Denis, 2026-11-10: "we never limit LLM output"; "we only add positive rules".
**Answers:** word caps and validators cut meaning out of replies. A rule against negations was
itself written as a negation (round 7). Prompt wording tuned against eight invented scenarios read
19 of 24 as progress (round 7): output is random, a few runs show contradictions to fix, and the
owner's corrections teach the rest.

## D-077 Pocket TTS stays after the listening test
**Status:** accepted, 2026-11-10, Denis.
**Decision:** Pocket TTS with the voice `stuart_bell` is the shipped voice and speaks every clause
as synthesised. Later listening tests (Phonon, Qwen 1.7B, LuxTTS, 2026-12-04) sounded as flat.
**Why:** temperature, `frames_after_eos`, spliced pauses and punctuation shaping gave no audible
difference (`research/notes/expressive_tts.md`, `delivery_samples.md`).
**Dropped:** delivery tags and time-stretch, which sounded artificial.

## D-427 One predicate for "Jarvis is speaking"
**Status:** accepted, 2026-11-15, orchestrator.
**Decision:** `SpeechOutputPort.speaking()` (an utterance is open) answers every decision whether
Jarvis speaks; `audio_started()` answers whether its audio began; `is_playing()` (samples reach the
device now) answers the echo questions. A held reply reads as not playing (D-579).
**Why:** between two clauses Jarvis is mid-utterance with silent speakers; the microphone gates
follow the sound.
**Dropped:** one predicate for every use.

## D-531 Pocket TTS heteronyms vary from run to run
**Status:** accepted, 2026-11-28.

**Decision:** whether Jarvis corrects heteronym readings of Pocket TTS.

**Chosen option:** left as it is.

**Reason:** Pocket TTS reads graphemes with no G2P and samples at temperature 0.3, so heteronyms
vary: "live today" read /laɪv/ in 22 of 24 runs and /lɪv/ in 2; "We live in Munich" /lɪv/ in 12
of 12.

## D-554 Speech groups queued sentences per engine call and pauses between paragraphs
**Status:** accepted, 2026-12-04.
**Amended by:** D-558, D-584.

**Decision:** `SpeechOutput` synthesises a reply's first sentence alone. Each later engine call
takes the queued sentences of its lane up to the next paragraph break, a blank line in System 1's
text, joined by spaces, and plays them as one player clause. Before the first call after a paragraph
break, the player plays a silence **(less the time the lane has been idle, D-558)** drawn from a
normal distribution with mean `speech.paragraph_pause_s` (1.0 s) and standard deviation
`speech.paragraph_pause_sd_s` (0.15 s), clipped to two standard deviations around the mean. The
silence is its own player segment: it belongs to no clause and counts toward no clause's played or
received audio. The reply's first audio and last audio carry no silence. The grouping is in the
engine-independent path, so Pocket TTS and Qwen3-TTS both take it; the Qwen grouped output is not
measured. A playback cut inside a group names the group's clause. A sealed clause credits its played
share of its words. An unsealed clause credits the words whose text ends within its played seconds
at the engine's speaking rate, `speech.pocket_chars_per_s` (15.5 characters a second, measured
2026-12-04) **(the spread and both speaking rates are constants, D-584)** or
`speech.qwen_chars_per_s` (14.0 characters a second, an estimate not yet measured), so a cut 2 s
into an unsealed Pocket group credits about 31 characters, rounded down to whole words. The clause's
ClauseStarted fires when its words start, after the silence, and its audio length excludes the
silence. The transcript keeps each sentence as written, its paragraph breaks included.

**Why:** Pocket pauses at full stops and shapes intonation across the sentences of one call
(measured 2026-12-04: a pause of about 0.7 s at full stops). Its time to first audio stays at 0.15
to 0.2 s for 500 words (measured 2026-12-04), so the first sentence alone starts the reply at once
and the later groups carry the prosody. The paragraph silence gives a reply its rhythm.

## D-558 System 1 speaks through the `speak` tool and learns the fate of each line by id
**Status:** accepted, 2026-12-06; the live test is pending. Amends D-540 (a draft's speech lines
rewind with the draft, and a rewound draft leaves no id) and D-554 (the paragraph pause is the drawn
pause less the time the lane has been idle).
**Amends:** D-065, D-484, D-554.
**Amended by:** D-560, D-563, D-570, D-573, D-575, D-577.

**Decision:** Every word the room hears comes from a `speak` call of System 1, one paragraph in
`text`, or `repeat` with the id of an earlier line. Text outside `speak` is System 1's own and
silent; `<|nothing|>` as the whole text keeps its meaning. The call's `text` is decoded as the input
JSON streams in (`ToolInputDelta`, `SpeakStream`) and reaches speech as sentences tagged with the
call's speech id, the last sentence ending in a paragraph break. The call's line takes the next id
`S<n>` of the session in `SpeechLedger` at the call's first token, `queued` when `Room.quiet()`
holds and `held` while someone speaks; the handler answers `queued as S3` or `held as S4: {owner} is
speaking, so you chose to hear {owner} out first`. A queued call returns once
`SpeechOutput.unplayed_s()` is under `speech.speak_queue_s` (30 s). Only a cut or held line produces
a message. A playback cut marks the cut line `cut` with its played words, the lines before it
`played` and the later ones `held`; **(`held`, `cut`, the notices and `repeat` left with D-570)** a
superseded listening reply leaves its queued lines `held`; a rewound draft drops its lines. The next
message that carries the owner's words opens with `[Listening]` when due and then one
`<task-notification>` block per cut or held line, in the CLI's shape (`task-id` the speech id,
`tool-use-id` the call's id, `status` `stopped`, a `summary` with where the line stopped or that it
was held and can be repeated), each delivered once. A `speak` call shows as the reply text and
counts as the text of its step for the queue's boundary; `[Action]` lines, tool rows and
`ToolCalled` belong to the other tools. `[Said aloud]` is the record of earlier lines, set to the
played words when a cut falls. Ids rise through the process; a new session keeps the lines still
queued for playback, so a reply that plays on reaches its own lines. A handler call receives the
completed, unanswered line whose text or `repeat` id equals its own, and the end of a query forgets
the answers it left open. A line cut while its call was still being written produces one notice that
names its played words, without ids. A stop between two calls marks the finished lines `played` and
holds the lines still waiting to play. `<|nothing|>` in the plain text of a reply with other plain
text yields the bare token alone. `SpeechInput.abandon()` publishes `SpeechAbandoned`, which `Room`
reads as the end of the owner's speech. One assistant turn over two utterances replaces both reply
entries of the transcript. The fork of a rewound draft repeats every message text sent after its
anchor (`Reply.since_anchor`), the draft's own last. The TUI shows Jarvis's words as an entry of the
transcript from the first clause of an utterance, growing with each clause and replaced in place by
the recorded turn; the live area holds the owner's partial only.

**Why:** the owner can ask what Jarvis said and where it stopped, and a line that stayed unheard
(held, cut, or rewound away) is a fact in the session that System 1 reads by id. The CLI renders a
`<task-notification>` in a user message as the outcome of an earlier call (measured 2026-12-06, two
models, idle and mid-turn, `research/notes/speak_study_background.md`), so the notices reuse a shape
the model reads. The queue cap bounds audio queued ahead of playback to 30 s, which covers up to
about 10 s of System 1 thinking between two calls with margin; the value is an assumption the owner
tunes. The pause after a paragraph is the drawn pause less the idle time of the lane so a paragraph
that arrives late starts after the drawn pause counted from the lane's silence.
`tests/sdk/test_live_speak_contract.py` (marked `sdk`) pins the CLI behaviours the design reads: the
transcript stores the call and its result, input fragments arrive before the call completes, and an
injected notice with the call's id reads as the outcome.
