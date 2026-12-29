# Decisions: Hearing: microphone, speech to text, wake, transcription

- One AEC3 in the audio helper removes Jarvis's voice; its reference is the played block less the
  cue (D-463, D-561).
- A voice above the gate for `barge_in_ms` stops him (D-469); muted, the address classifier judges
  his name (D-542).
- Cost per audio block stays constant, and long audio runs in bounded windows (D-092, D-093).

## D-009 Half-duplex is the fallback with echo cancellation off
**Status:** accepted, 2026-11-06, orchestrator.
**Decision:** With `audio.echo_cancel` off the microphone is muted while a player lane plays and
300 ms after. Echo cancellation on is the shipped path (D-463, D-465, D-472).
**Why:** every surveyed project with an open microphone beside speakers reports self-interruption.
**Dropped:** macOS voice processing and speexdsp as the first echo path (D-463 has the outcome).

## D-048 One listening gate, awake by name
**Status:** accepted, 2026-11-08, orchestrator.
**Amended by:** D-542.
**Decision:** `Listening` holds the gate and its reason. It closes after `listen.idle_s`, at the
mute key, or on a reply that called `mute`. While closed the microphone keeps running into the name
search; a hit reopens one utterance from the start of the sentence carrying the name. Text mode is
typed only. The name is judged by the address classifier (D-542).
**Why:** the name is the one way back without a key.
**Dropped:** stopping the microphone while muted.

## D-049 The muted path transcribes speech segments with the shared Parakeet
**Status:** accepted, 2026-11-08, orchestrator.
**Amended by:** D-542.
**Decision:** Silero segments the muted microphone and the one streaming Parakeet feeds the name
search, where the address classifier judges a sentence that holds it (D-542). The path loads no
second model and gives the name as a partial in about 1.0 s. Measured:
48.8% of one core on nearly continuous speech, 31.6% on pause-rich speech.
**Why:** the muted path transcribes speech alone, with the model already loaded.
**Dropped:** Parakeet on the whole muted stream (56-57% of one core). An always-on keyword spotter
(2-5% of a core) waits for its recall and false accepts to be measured (BACKLOG).

## D-068 The wake reads punctuation (the comma rule)
**Replaced by:** D-542.
A muted Jarvis woke on its name by the punctuation around it (comma or sentence mark, no word list).
The comma appears where nobody addresses him and goes missing where he is addressed; the classifier
reached precision 0.89 against 0.70 (D-539, D-542).

## D-092 Constant work per audio block
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-584.
**Decision:** partial jobs merge, the utterance buffer grows in place, the lexicon fix covers only
the tail (the last 50 words, a constant, D-584), the name search starts from its last word: the
tenth minute of speech costs what the first second does.
**Why:** measured before: at minute 10 the partial queue was 85 deep and the lexicon fix took
14.13 ms over 1,372 tokens, against 1 and 1.81 ms at minute 1
(`research/notes/r7_hearing_measure.md`).
**Dropped:** discarding waiting partial jobs, which loses the words of their chunks.

## D-093 Long speech is transcribed in bounded windows
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-584.
**Decision:** `WindowedPass` cuts at the longest silence in a window's second half, joins on the
utterance clock, keeps the earlier copy of a repeated word and clears MLX's cache between windows.
Window 30 s, overlap 2 s (constants, D-584).
**Why:** one pass over 300 s peaks at 6,648 MB, above the 6 GB for all local models. Windowed: 300 s
in 5.65 s and 600 s in 11.91 s, both at a 2,573 MB peak, the model included.
**Dropped:** a split at a fixed length, which cuts inside words.

## D-094 System 1 mutes itself with the `mute` tool
**Status:** accepted, 2026-11-13, Denis.
**Decision:** muting is the model's act, through the `mute` tool. A silent reply to a passing
remark keeps Jarvis listening; speech that belongs elsewhere gets `<|nothing|>` with `mute`.
**Why:** silence in passing is normal; Jarvis learns the boundary cases from the owner's
corrections.
**Answers:** round 7 muted on any silent reply.
**Dropped:** a code rule that mutes on silence, and an apology after a mistaken wake.

## D-463, D-465, D-472 Echo cancellation on a plain microphone, in its own process
**Status:** accepted, 2026-11-22 and 23, Denis (463, 472); orchestrator (465).
**Amended by:** D-473, D-529, D-543, D-561.
**Decision:** one livekit AEC3 per run on a 24 kHz duplex stream, both sides resampled to 16 kHz in
the same callback, run by the audio helper process over shared-memory rings (the launch and restart
are D-473's; the canceller renews after an audio slip, D-529, and the reference leaves out the cue,
D-543, D-561). A stream that cannot open falls back to two streams aligned by device time.
**Why:** Denis: macOS voice processing ducks other apps, and a canceller holding Jarvis's exact
samples lets a normal voice interrupt. A warmed AEC3 removes 40-63 dB offline
(`research/notes/r11_echo.md`). Two streams matched in Python gave 5-17 dB live, the delay moving
up to 9 ms within a reply; one callback fixes played block to recorded block (46.4 dB). Its own
process: late callbacks of 40-56 ms came while speech models ran beside it
(`r11_audio_process.md`).
**Dropped:** macOS voice processing with its ducking, and `self_duck_db`.

## D-469 A voice over Jarvis stops him
**Status:** accepted, 2026-11-22, Denis.
**Decision:** while Jarvis speaks the room is assumed quiet: voice above the foreground gate for
`audio.barge_in_ms` (300 ms, Denis, raised from 100) within a sliding window interrupts, and the
utterance keeps its audio from the first burst. The window is 1.5 s in the code
(`BARGE_WINDOW_S` in `speech_input.py`); the entry of that day states 1.0 s.
**Why:** the canceller carves a voice into bursts of 64-416 ms. It also leaks the opening of each
reply, so the first moments of playback are held out (`research/notes/r11_echo.md`, "Double talk
II": 7 of 8 interruptions, no false start on Jarvis alone).
**Dropped:** interrupting by the name alone.

## D-476 Transcription mode
**Status:** accepted, 2026-11-23, Denis.
**Amended by:** D-536, D-591.
**Decision:** Control+Command+Z, once bound, records everything heard into the owner's cursor while
Jarvis stays muted. It records and pastes once (D-536), and the shipped settings bind no key.
System 1's `transcribe` tool left with D-536.
**Why:** he wants a dictation transcriber in any field while Jarvis stays quiet, and a sound for
each switch he makes; the off cue is the on cue a minor third lower.

## D-490 Transcription v2: the collection, the caret, sessions, joins and the key tap
**Replaced by:** D-536.
Transcription v2 collected pieces, joined them at the caret and tracked key taps. Dictation reads
best as one paste of the finished text (D-536).

## D-502 The collection always arrives; joins run only where text is replaced in place
**Replaced by:** D-536.
The clipboard collection went in ahead of each piece, and joins replaced text in place. One paste
per recording ends both (D-536).

## D-529 The echo canceller renews at the first reply after an audio slip
**Status:** accepted, 2026-11-28.
**Amends:** D-463.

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

## D-536 Transcription records and pastes once
**Status:** accepted, 2026-11-29; supersedes D-519.
**Replaces:** D-490, D-502.
**Amends:** D-476.
**Amended by:** D-591.

**Decision:** how transcription turns speech into text at the cursor.

**Chosen option:** transcription is off until `ui.global_keys` binds `transcribe`; the shipped
configuration binds no key. The first press closes the listening gate and starts a `Dictation`:
`SpeechInput` sends every block that passes the half-duplex gate to it, and it streams the audio
to Parakeet. In each partial, the words up to the last `.`, `?` or `!` that another word follows
are the settled part; when it reads the same in `STABLE_PARTIALS` (2) partials in a row and ends
within the stream's timed span, its lexicon-corrected text is committed, the audio up to that
word's end is dropped and the stream starts again there. A comma commits nothing. When the audio
since the last commit nears the timed span (2 s
below it), the recording cuts at the quietest stretch, queues a batch pass over the audio before it
and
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

## D-539 A muted Jarvis wakes when the address classifier judges the sentence speaks to him
**Status:** accepted, 2026-11-30. Supersedes D-068 for the muted gate.
**Amended by:** D-542.

**Decision:** how a muted Jarvis judges a sentence that holds his name.

**Chosen option:** with `listen.wake_model: classifier` and models/address_classifier.npz present,
`NameGate` hands the words in view, each name window replaced by `[NAME]` with its trailing
punctuation, to `AddressClassifier`: a logistic head on nomic-embed-text vectors
(`classification: ` prefix) trained by tools/train_address_classifier.py on 600 generated
sentences over 20 names and 338 labelled log sentences. A probability of at least
`listen.wake_threshold` (0.5) wakes him. Without the weights, or with `wake_model: comma`, the
punctuation rule of D-068 judges. **(the classifier alone judges, D-542)** Interrupting Jarvis while
he speaks is unchanged.

**Why:** a comma from Parakeet appears where the owner is not speaking to Jarvis, and goes missing
where he is. On the owner's logged sentences (grouped two-fold split) the comma rule reached
precision 0.70 and recall 0.75, the classifier 0.89 and 0.89, at 15.6 ms per sentence
(research/notes/name_classifier.md).

## D-542 The address classifier ships in the repository and is the only judge of an addressing name
**Status:** accepted, 2026-11-30. Amends D-539; supersedes D-068 for the muted wake and for typed
lines.
**Replaces:** D-068.
**Amends:** D-048, D-049, D-539.
**Amended by:** D-559, D-578, D-582, D-584.

**Decision:** how Jarvis judges a sentence that holds his name, and which paths ask.

**Chosen option:** `AddressClassifier` is a logistic head (C=16, balanced classes) over the
nomic-embed-text vector (`classification: ` prefix) **(EmbeddingGemma, D-559; without an embedder a
name counts as addressed, D-582)** of the sentence's window, up to 12 words
before the first `[NAME]` and 8 after the last, joined with six punctuation indicators around
`[NAME]` (comma or sentence mark after it, sentence mark or text start before it, comma before it,
text end after it, text start before it). Its weights, `src/jarvis/audio/address_classifier.npz`
(774 coefficients and an intercept, no training text), ship in the repository and always load;
tools/train_address_classifier.py writes them. A probability of at least `listen.wake_threshold`
(0.5) counts as addressed. `NameGate` asks it for every muted name and for every typed line
during a reply (`TurnController._submit_text`). **(muted names alone, D-578; the threshold is a
constant, D-584)** The punctuation rule, `listen.wake`,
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

**Answers:** round 7 removed the comma wake rule without asking why it existed; the comma stopped
false wakes. A behaviour the owner chose changes on his word, and a replacement is measured against
it.

## D-543 The cue never trains the echo canceller
**Status:** accepted, 2026-12-01.
**Amends:** D-463.
**Amended by:** D-561.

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

## D-555 Utterance dump records each utterance's audio and timing
**Status:** accepted, 2026-12-05.
**Amended by:** D-584.

**Decision:** `UtteranceDump` saves each utterance the owner speaks under
`data/utterance_dumps/<YYYYMMDD-HHMMSS>-<utterance_id>/` as `audio.wav`, 16 kHz mono float, the
utterance's audio from its pre-roll to its close, and `meta.json`, with the utterance id,
`start_ts`, `closed_ts`, how it closed (`flush`, `close` or `abandon`), every speech start and stop
edge with its timestamp, every partial transcript published for it with its published time, its
`audio_end_ts` and its text, and the final text when it closed through flush or close. `SpeechInput`
hands a copy of the open utterance to the dump at each of those three closes when no dictation runs;
the daemon thread writes the folder, and the newest `audio.utterance_dump_keep` (500) folders are
kept. **(a constant, D-584)** `audio.utterance_dump` is off by default and on in the local config.

**Why:** turn-taking measurements need the owner's real utterances under the current architecture,
with the VAD edges and the partial transcripts as the bus published them.

## D-556 The final pass leads at a pause
**Status:** accepted, 2026-12-05; the live measurement is pending.

**Decision:** At a VAD stop edge, `SpeechInput` skips `drain()` when `turn_text_only()` holds and
its own state is listening: not muted, no muted name search pending, no barge-in candidate, no
dictation. `turn_text_only` is `TurnController.final_carries_stop()`, true in `user_speaking` with
no backchannel verdict pending. The pending sub-chunk stays in the stream and the batch final covers
it. Every other state runs the drain as before.

**Why:** the drain's streaming partial queues on the single `stt` thread ahead of the batch final,
and the final waits behind it. Measured 2026-12-05: "Transcript started" to "Transcript read" 0.58 s
median, against 0.06 to 0.17 s for a bare final. The target is the bare final's time at the pause.
The backchannel verdict reads the partial's words, and the name gate, wake and barge decisions read
the streamed text, so those states keep the drain.

## D-561 The echo reference is the played block less the cue; the reflex's phrases address the owner as "sir"
**Status:** accepted, 2026-12-16; Part A of the reflex round 2 plan. Amends D-543 (a cue block
reaches the canceller with a zero reference) and D-560 (the phrases and their `{owner}`
placeholder).
**Amends:** D-463, D-543, D-560.
**Amended by:** D-564.

**Decision:** The cue ring of the audio helper carries the float32 samples the player mixes into
each block, zeros where no cue plays. The helper's reference for a block is the played samples less
those cue samples; the canceller's far end and the block `EchoReset` judges are that reference. A
block that holds only a cue gives zeros, and a block with speech keeps the speech as its reference.
The reflex's phrases are written with "sir" in place of `{owner}`; `Reflex` no longer takes the
owner. An utterance of more than `reflex.long_words` (40) words **(30, D-564; a constant, D-584)**
draws the `long` phrase of its class where the class has one. The preset's keys are the nine head
classes, each holding the phrases of its class in the reflex table.

**Chosen option:** The cue samples travel with the played samples through the rings, so the
reference is computed where the played block is. `AudioPlayer` reports the mixed samples through
`time_info.cue` in the same callback that writes the block.

**Why:** A cue mixed into a block that also carries speech made the canceller treat the whole block
as a cue, so the speech's echo reached the canceller with no reference. Every phrase carries the
owner's form of address in its text, so the placeholder has no work left.

**Not in Part A:** The bare-vocative rule ("Jarvis." alone while listening, woken by name) is not
built: a muted "Jarvis, you there?" gets the wake chime and its presence phrase, and speech within
the commit floor rewinds the opener. The phrases of the other table classes wait for the head that
emits them (Part B).

## D-591 Transcription runs by itself, one Jarvis per data folder, two cutting rules stay
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-536.
**Amends:** D-476, D-536.

**Decision:** `jarvis --transcription` runs the transcription key alone over `Machine`'s
recogniser, keys, typer and badge. The microphone is open for the whole run: the software path
opens in 0.06 ms on a synthetic stream, a real device's start is unmeasured, and a recording has
no pre-roll; a press that finds it silent for a second opens it again. Voice, text and transcription
take an `flock` on `data/run/instance.lock`; the
subcommands take none; a system or disk without `flock` starts without it. `Dictation` and
`SpeechInput` keep their own cutting rules.

**Why:** dictation is wanted with Jarvis closed. Two programs on one data folder would share the
database, the logs and the keys. Over 200 synthetic speeches with passing punctuation (q = 0.02)
the two rules give the same text in 40; either rule for both costs batch passes on the `stt`
thread or a sentence fixed 1.2 s later (`research/notes/r17_longspeech_trial.md`).
