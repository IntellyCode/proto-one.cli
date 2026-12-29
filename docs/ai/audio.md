# audio: hearing

**Owns.** Everything from microphone to text. `SpeechInput` loads its `Recognizer` (the machine's,
Parakeet on a Mac) and Silero VAD, opens
the microphone through the audio helper process (`DuplexAudio` over `helpers/`: one 24 kHz duplex
stream, `DuplexChild`, or two streams aligned by DAC/ADC timestamps, `TwoStreamChild`), cleans
each block against the block played in the same callback (`EchoCanceller`, livekit AEC3;
`EchoReset` swaps in a fresh canceller after an audio slip), opens utterances with pre-roll,
streams 0.5 s chunks to Parakeet (`StreamingTranscriber`, `stt` thread), corrects finals with the
lexicon, and publishes `SpeechStarted`, `SpeechStopped`, `PartialTranscript`, `FinalTranscript`,
`VoiceBargeIn`, `NameHeard`. The muted gate: `Listening`, `NameGate`,
`MutedNameSearch`, `AddressClassifier` (a logistic head over EmbeddingGemma of the words around
the name). Transcription mode: `Transcription`, `Dictation` (stream, commit stable sentences,
paste once). Dumps: `EchoSpans` groups the microphone blocks into playback spans and `EchoDump` writes each
span to disk; `UtteranceDump` writes each utterance.

**Platform.** `StreamingTranscriber` imports `mlx` and `parakeet_mlx` where it calls them, so the
module loads without them; it names its `Weights`. `words.py` imports `AlignedToken` under `TYPE_CHECKING`.

**Contract.** `SpeechInputPort` (`load`, `open`, `set_muted`, `flush`, `abandon`,
`transcript()`, ...). Every voice heard is the owner's.

**Example.** Jarvis speaks; the owner says "wait". The played block minus its cue samples is the
reference (D-543, D-561); AEC3 removes Jarvis's voice; 300 ms of voiced time within 1 s passing the
`ForegroundGate` publishes `VoiceBargeIn` (D-469); `turns` stops the reply.

**Decisions in force.** D-009 half-duplex fallback; D-048, D-068 the listening gate and the comma
rule (Denis's; changes only on his word); D-049 muted path on Parakeet; D-092 constant work per
block; D-093 bounded windows; D-463, D-465, D-472 AEC3 in a duplex helper process; D-469 barge-in;
D-476, D-490, D-502, D-536 transcription; D-529 canceller renews after a slip; D-539, D-542 the
address classifier judges a muted name; D-543 the cue never trains the canceller; D-555 utterance
dumps; D-556 the final pass leads at a pause.

**Mistakes made here.** Removing the comma wake rule without asking why it existed (round 7): the
comma stopped false wakes. Experiments on recordings from a retired pipeline (2026-12-05): a
measurement uses data recorded by today's architecture (echo dumps, current logs).

**Complexity leaks.** Transcription mode (dictation, paste, badge) is a second product inside
hearing. 35 files; the echo dump takes `EchoSpans`, `EchoDump` and `EchoReset`.

**Open.** Self-interruption at the first reply after start (canceller not yet adapted; tuning
unless it recurs). Input Monitoring key tap and the collection insert of transcription v2 (parked
2026-11-26).

**Tests.** `tests/audio/` (30 test files, synthetic audio); `-m models` for real weights;
`tools/echo_check`, `tools/voice_harness.py`. Evidence: `r11_echo.md`, `r13d_echo.md`,
`r11_audio_process.md`, `vad_threshold.md`, `r15_ane_parakeet.md`, `name_classifier.md`.
