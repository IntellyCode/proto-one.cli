# speech: Jarvis's voice out

**Owns.** `SpeechOutput`: TTS (Pocket TTS by default, Qwen3-TTS by `tts.engine`) on one `tts`
thread, one engine call per group of queued clauses (the first clause alone, then the rest of the
paragraph), a pause of `speech.paragraph_pause_s` between paragraphs; `AudioPlayer` (one clip queue,
`PlaybackChanged` edges, `ClauseState` per clause; `label` starts a clause id afresh, so a reply's
failure line speaks under its id); `keep` renders a text once into a clip (the
reflex phrases at startup); `utterance_cut` names the `speak` call a cut fell in; `unplayed_s`
paces the speak tool; `Cues` (on and off sounds); `WindowedPass`; `TextSpeechOutput` (text mode);
`SpeechRouter` (the one show-or-speak switch, D-098).

A voice that fails after words sounded ends `say` with a result that carries the cut and `failed`;
before the first word the error propagates.

**Contract.** `SpeechOutputPort`: `say`, `keep`, `stop`, `hold` (no clause starts while held;
`is_playing` then reads the sounding clause alone), `is_playing`, `speaking`,
`audio_started`, `unplayed_s`. `speaking()` is
the one predicate for "Jarvis is speaking" (D-427).

**Decisions in force.** D-077 Pocket TTS unchanged after the listening test; D-098; D-427;
D-531 Pocket's heteronyms vary run to run; D-554 grouped engine calls and paragraph pauses.

**Facts (2026-12-05).** Pocket follows natural marks: "..." holds a pause, "—" breaks; extra
commas and newlines do nothing. A cue clip costs almost as long to make as to play (0.19-0.56 s),
so clips are made once per startup. Phonon, Qwen 1.7B and LuxTTS sounded as flat as Pocket.

**Complexity leaks.** `WindowedPass` transcribes long audio (a hearing concern) and lives here.

**Tests.** `tests/speech/` (11 files). Evidence: `r14_tts_landscape.md`, `expressive_tts.md`,
`delivery_samples.md`, `r15_voice_latency.md`.
