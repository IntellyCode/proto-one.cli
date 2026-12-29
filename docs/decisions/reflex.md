# Decisions: The reflex: the first sound of a reply

- Shipped off (`reflex.enabled`); a gate and a class head pick a preset phrase (D-560, D-564,
  D-567).
- A head ships when its paired coverage gain has a lower bound above zero (D-566).
- Real turns and an independent test set decide (D-567).

## D-560 The reflex: a content-free opener that plays first when the turn commits
**Status:** accepted, 2026-12-06; the acceptance run and Denis's live test are pending. Amends D-540
(a draft's opener line rewinds with the draft) and D-558 (an opener is a `speak` line of the session
that the model did not write).
**Amends:** D-558.
**Amended by:** D-561, D-563, D-564, D-566, D-567, D-584.

**Decision:** At the pause that sends the owner's words to System 1 (`turns.start_silence_s`), a
softmax head on the EmbeddingGemma vector of the owner's words since the anchor picks one of nine
classes (greeting, presence, task_ack, understood, thinking, thanks_received, goodbye, good_night,
silence). **(a gate and a head over 26 classes, D-564, D-567, on sentence segments, D-566)** A class
other than `silence` whose probability reaches `reflex.threshold` draws a phrase from
`config/presets/<preset>.reflex.yaml` (greetings by time of day, with and without the owner's name).
The phrase is the first line of System 1's reply: the session holds it as a `speak` call answered
`queued as S<n>` (a `queued` ledger line), and System 1's turn starts behind it. Nothing of a reply
plays before `turns.commit_silence_s` (1.0 s) of silence after the owner's last word; at the commit
the opener plays first, from a clip rendered at startup, then System 1's lines. Speech inside that
second rewinds the draft, opener included. At most one opener plays per reply: once an opener's
audio plays the reflex stays off until that reply ends or is interrupted. `reflex.enabled` switches
it. **(shipped off; `reflex.threshold` became a gate and a class threshold, D-564, constants since
D-584)**

**Chosen option:** The injection plumbing of `research/notes/reflex_injection_test.md` 1d, in
`SdkSession.ask(prompt, injected)`: the owner line as a user message with `shouldQuery: false`; the
CLI's zero-turn `ResultMessage` (metered, not yielded); then the assistant `speak` tool_use
(carrying the session's model name, which the SDK's message parser requires of the echo) and the
user tool_result. The CLI's echo of the injected call is skipped by its id. The opener is a
`SpeechLedger.inject` line: `queued`, with its text, outside the handlers' ready list. The opener's
unit reaches the reply with the query's first message, after the CLI accepted the query and the
injected lines; an interrupt before the acknowledgement ends the `ask()` with nothing written; the
session's rewind point skips the CLI's echo of the injected call. Typed lines run no reflex. The
reflex's DEBUG line carries the utterance id and the judged text for retraining. The commit floor is
one rule in `UtteranceTracker.advance`, so it applies to every reply. `SpeechOutput.keep` renders
each phrase once into a clip that a group of that text plays; `AppLifecycle` renders the clips as a
background task right after startup.

**Why:** the owner hears a fitting first sound about one second after he stops, System 1 continues
behind it without repeating it (the transcript order user, assistant `speak`, user result makes the
opener System 1's own line; 0 repeats in 88 fitting runs), and the replies that need thought lose
nothing. The classes come from the first sentences of System 1's own replies since 2026-11-26
(`research/notes/reflex_study_classes.md`); short answers stay with System 1.

**Assumptions:** The injection plumbing relies on the CLI's `shouldQuery` field and its zero-turn
acknowledgement, undocumented in CLI 2.1.337; `tests/sdk/test_live_reflex_injection.py` fails the
day either changes. `reflex.threshold` 0.94 comes from the held-out report of `tools/train_reflex.py
--labels` (the lowest threshold with false openers on held-out silence under 5%: 4.7% of 870 turns);
the weights are fit on 1,102 owner turns labelled by Sonnet from the class definitions
(`research/notes/reflex_relabel.md`) and 694 invented sentences (`tools/reflex_examples.py`, free of
the owner's sentences and of names from his turns). Held-out macro recall over the eight opener
classes is 0.44; `task_ack`, `understood` and `thinking` recall stays low (0.31, 0.17, 0.14), and
95% of unfinished drafts judge as silence. The clips render once at startup with the owner's name
known then.

## D-564 The reflex is a speak gate and a class head; a family fallback plays when the class is unsure
**Status:** accepted, 2026-12-16; Part B amendment 12 of the reflex v2 plan. Supersedes the head
shape of D-562 and the single `reflex.threshold` of D-560 and D-562.
**Amends:** D-560, D-561.
**Amended by:** D-566, D-567, D-584.

**Decision:** The reflex reads one embedding of the window of the owner's words (the first 175 and
the last 175 words, the whole text at 350 words or fewer) and runs two linear heads on it. **(MLP
heads, D-567, on sentence segments, D-566)** The gate is binary, speak against silence, and fires at
`reflex.gate_threshold`. **(0.928, D-567; the thresholds are constants, D-584)** The class head
covers every class of the preset, with presence_check and vocative merged into presence_check. Its
probabilities over the speaking classes are renormalised; the top class plays its phrase when its
probability reaches `reflex.class_threshold` (0.4), and below it the fallback phrase of the speaking
family with the highest summed probability plays. Each class of `config/presets/jarvis.reflex.yaml`
carries a `family` (done, now, wait or silence), and the file holds one fallback phrase per family.
`reflex.long_words` is 30. `ReflexHead` is a linear softmax; the hidden layer and the length input
of D-562 are removed.

**Chosen option:** `tools/train_reflex.py` fits both heads with class-balanced logistic regression
(C = 4) on `synthetic.jsonl` and `real.jsonl` under `<data>/reflex/`, reusing `emb.npz`, and writes
`src/jarvis/reflex/reflex_gate.npz` and `reflex_head.npz`. The gate threshold is the lowest value at
which the gate fires on at most 5% of the real silence rows out of fold, in five folds grouped by
conversation; each fold trains on the synthetic rows and four fifths of the real rows and scores the
held-out fifth. The trainer prints the threshold, the false openers and the coverage, and
`reflex.gate_threshold` carries the value. The preset's default line that tells System 1 to open a
task with "On it" leaves `config/presets/jarvis.preferences.md`; the reflex carries the opener.
`tools/build_reflex_dataset.py` and `tools/reflex_examples.py` are removed: the trainer reads the
two JSON Lines files directly.

**Why:** The single 25-class threshold covers 0.28 to 0.32 of finished turns at 5% false openers on
the experiment's splits; the gate covers 0.42 at 5% on validation, and the class head's fallback
turns the low-probability turns into the family line most often right
(`research/notes/r16_two_stage.md`).

**Assumptions:** The family of each class is the experiment's (`PROMISE` in
`data/reflex/scripts/lib.py`). The fallback phrases are not rated. The out-of-fold false-opener rate
is measured on the real rows (the trainer's printout); the val-to-test drift of the experiment
(0.049 to 0.078 at 5%) indicates that new turns may differ. `reflex.class_threshold` 0.4 comes from
the experiment's grid over the class threshold, not from cross-validation.

## D-566 Reflex v3: sentence segments, the assistant's previous line and a sympathy class
**Status:** accepted, 2026-12-17; round 16, reflex v3 Parts A to B2. Supersedes the input of D-564
(one embedding of the utterance window); its gate, class head, family fallback and thresholds stand.
**Amends:** D-560, D-564.
**Amended by:** D-567, D-584.

**Decision:** The orchestrator decided the following.
- The preset holds 25 classes; `sympathy` (family now) joins the 24 of v2.
- The previous line of the assistant is an input: `ReflexInput` renders its last 60 words, aliases
  of the name read as the name.
- The owner's words are the 350-word `head_tail` window split into sentence segments (G1): sentences
  over 40 words are cut into 25-word chunks, at most 8 segments. The vector holds the mean of the
  segment vectors, the vector of the last segment, the vector of the previous line (zeros when
  absent) and the flag `has_previous`: 2,305 values (`ReflexFeatures`). The gate and the class head
  stay two linear softmaxes (C = 4). **(MLP heads, D-567)**
- The real rows carry half of the training weight (`real_share_weights`: class balance within the
  synthetic and within the real rows, then the sources scaled to 0.5 and 0.5).
- The synthetic rows are the validated generated rows plus programmatic unfinished prefixes
  (`tools/reflex/drafts_cut.py`: a speaking row of at least 12 words cut at a function word becomes
  a `silence_unfinished` row).
- `reflex.window_words` and `reflex.window` leave the config; the window is fixed inside
  `ReflexInput` and the weights are trained on it. `reflex.gate_threshold` is the value `python -m
  tools.train_reflex` prints.

**Chosen option:** G1 over the plain window (S0) and over the network heads. The experiment note
(`research/notes/r16_reflex_v3_experiments.md`; out of fold over 1,781 real rows at 5% false
openers, real share 0.8, dataset `v3cut`) measured coverage S0 0.661 [0.573, 0.731], G1 0.835
[0.758, 0.884], G2 (a network over the same segments, 3 seeds, 60 epochs) 0.873 [0.776, 0.927], E2
(screen, 25 epochs) 0.911 [0.769, 0.950]. Paired, G1 minus S0 is +0.174 [+0.085, +0.240]; G2 minus
G1 is +0.038 [-0.008, +0.083]; E2 minus G1 is +0.076 [-0.017, +0.117]. The rule: a more complex
model ships when its paired coverage gain has a lower bound above zero. G1 passes against S0, G2 and
E2 fail against G1, so G1 ships.

**Why:** Coverage at a fixed false-opener rate is what the owner hears as a reply that opens at the
right time; the sentence segments carry the gain, the previous line adds little to the class head
(exact class 0.60 for S0 and G2). G1 names the exact class slightly less often than S0 (paired exact
class among fired rows -0.040 [-0.078, -0.004]; over all speaking rows -0.034 [-0.059, -0.007]), a
cost the coverage gain outweighs.

**Assumptions:** The real rows are one speaker; the weight share 0.5 is a middle value between the
experiment's 0.8 (best coverage) and the synthetic held-out cost of a high share (G1 coverage on
synthetic rows falls from 0.832 to 0.692 at 0.8). The shipped weights' out-of-fold figures (trainer,
real share 0.5, `v3cut`): `reflex.gate_threshold` 0.761 gives false openers 0.049 and coverage
0.843; among fired speaking rows the exact class is 0.587, the right promise family 0.789 and the
wrong promise 0.211.

**Answers:** every number in a design names its measurement or is called a default: 60 words of the
previous line and 8 segments shipped unmeasured and were explained as choices.

## D-567 Reflex v3.1: MLP heads, backchannel silence, sharp labels, twins and long turns
**Status:** accepted, 2026-12-17; round 16, reflex v3.1. Supersedes the heads and the class set of
D-566; its input (sentence segments capped at 8, the previous line's last 60 words) stands;
`reflex.gate_threshold` moves from 0.761 to 0.928.
**Amends:** D-560, D-564, D-566.
**Amended by:** D-584.

**Decision:** Denis's words: "Usually okay/yeah can be ignored. Usually it is parakeet generating
words when non where said! Like that is a clear example of a thing to stay silent and at this point
we added context ot be able to distingsuih that". The orchestrator decided the following.
- The preset holds 26 classes: `silence_backchannel` (family silence, no phrases) joins
  `silence_unfinished` and `silence_not_for_me`. Closing backchannels ("okay", "yeah", "mm") after a
  result, a finished answer, an explanation or an apology, and stray one-to-three-word fragments
  with nothing addressable take it; after an offer, proposal or read-back the label is `go_ahead`,
  after a question `statement`.
- `ReflexFeatures` holds the mean, the last and the maximum of the segment vectors, the previous
  line's vector and the flag: 3,073 values. Both heads are the harness's `mlp_two`: one hidden layer
  of 256 units with GELU, a gate unit and a class layer. `ReflexHead` reads `w1` and `b1` from the
  weight file when present; the numpy forward uses the exact GELU (`scipy.special.erf`) and matches
  torch within 1e-5. `tools/train_reflex.py` trains the net in torch (4 threads, AdamW 1e-3, weight
  decay 0.01, dropout 0.2, batches of 256, up to 40 epochs, early stopping on a tenth of the
  synthetic groups, real share 0.5) and writes each head's file with its own copy of the hidden
  layer.
- The training rows are `synth_sharp` (the votes of the backchannel relabel and the sharp boundary
  relabel of the eight confused class pairs), `synth_cut`, `synth_twins` (4,489 contrastive rows)
  and `synth_long` (1,500 spoken turns of 41 to 300 words) with `real_sharp`. `tools/reflex/` holds
  the steps (`v31_*`) and their briefs.
- The user segments keep the first 2 and the last 6 (at most 8). The 16-segment cap scored the same
  within noise and doubles the Gemma batch on long turns (p90 105 ms over 40 words).

**Chosen option:** `mlp_two` over the best linear head. Paired on the real rows out of fold,
coverage +0.082 [+0.046, +0.126] and exact class over all speaking rows +0.009 [-0.006, +0.022]
(`research/notes/r16_reflex_v31_arch.md`). The sharp labels, the twins and the long turns moved the
real-row coverage inside the noise (twins -0.020 [-0.044, +0.015]; twins and long -0.015 [-0.052,
+0.022]) and raised the exact class on the independent test set by 0.006 to 0.007; they stay as data
of Denis's vision (turns judged by their act).

**Independent test set:** the synthetic test set (8,372 clean and 8,778 speech-to-text rows, checked
for novelty against the training rows) gives exact class 0.91 over the speaking rows and coverage
0.741 clean and 0.233 on the speech-to-text copies at the real-row threshold. The copies carry 2.4
artifacts each, 3.4 times the measured rate, and a dropped final stop and a lowercase start, the
marks the training data pairs with unfinished turns, hold most of the loss
(`research/notes/r16_reflex_v31_stt_check.md`).

**Out-of-fold figures of the shipped weights** (trainer, real share 0.5, v3.1 rows with twins and
long turns): `reflex.gate_threshold` 0.928 gives false openers 0.049 and coverage 0.880; **(the
threshold is a constant, D-584)** among fired speaking rows the exact class is 0.619, the right
promise family 0.819 and the wrong promise 0.181. The harness's `mlp_two` on the same rows has
coverage 0.884 [0.816, 0.930] at threshold 0.888.

**Answers:** a hold-out split from the training generator's own briefs read as evidence (0.93
against 0.59 on his speech): the independent test set and his real turns decide. A label "okay"
after a result given a sound by the letter of "every finished turn gets a sound" went against the
vision. Classes merge only when one phrase set fits both. Architecture searches ran the fan at 100%
for two hours: capped threads and screens before full runs.
