# reflex: the first sound of a reply

**Owns.** `Reflex.opener(text, previous_line, utterance_id) -> Opener | None`, one call. Behind it:
`ReflexInput` cuts the assistant's previous line (last 60 words) and the owner's sentences (window
175 + 175 words, chunks of 25 over 40 words, at most 8 segments) into texts; one awaited
`Embedder.embed` (EmbeddingGemma 300M on MLX); `ReflexFeatures` makes 3,073 values (mean, last
and max of the owner's sentence vectors, the previous line's vector, `has_previous`); two MLP
heads (`reflex_gate.npz` silence/speak, `reflex_head.npz` 26 classes, hidden 256, GELU);
`ReflexPhrases` from `config/presets/<preset>.reflex.yaml` (classes with families done, now, wait,
silence; phrases by language, time window and length; one fallback per family).

**Example (illustrative numbers).** "Can you check my mail?" after Jarvis said "Morning, sir." The gate gives speak 0.97
(above `GATE_THRESHOLD` 0.928); the class head gives `task_lookup` 0.71 (above
`CLASS_THRESHOLD` 0.4); "Let me check, sir." plays from a kept clip when the turn commits
and enters System 1's session as its own queued speak call (D-560), so one voice speaks.

**Switch.** `reflex.enabled` is `false` in the shipped settings; the machine needs an embedder.

**Record.** The opener is recorded as `opener_text` on the reply's assistant turn (source
`system1`), and the reflector reads it on its own row as `[reflex]`, with the rest of the reply
on a `[reply]` row.

**Decisions in force.** D-559 EmbeddingGemma; D-560 opener plays first at the commit; D-561 phrases
say "sir"; D-564 gate plus class head, family fallback; D-566 sentence segments and the previous
line; D-567 v3.1 MLP heads, `silence_backchannel`, sharp labels; D-568 the Embedder's thread.

**Mistakes made here.** Labels at 80% teacher agreement reported as results (12-16): label quality
first. A synthetic hold-out split from the generator's own briefs read as evidence: an independent
test set and Denis's real turns decide. Merging classes on confusion alone: classes merge only when
one phrase set fits both. A model call on the event loop, unmeasured: 82.9 ms of loop lag, now
1.9 ms on its own thread.

**Numbers (v3.1, out of fold).** Coverage 0.880, exact class 0.619, right family 0.819; judgement
p50 29 ms. Weakest spot: 18-23% of real not-for-me turns fire.

**Open.** Kept for a later self-improvement round (Denis, 2026-12-18): other encoders
(Qwen3-Embedding downloaded), augmentation from the Parakeet error spec, phrase accuracy, the
weight of real turns. Training: `python -m tools.train_reflex`; data `data/reflex/v31/` (local
only); pipeline `tools/reflex/README.md`.

**Tests.** `tests/reflex/`. Evidence: `r16_reflex_v3_results.md`,
`r16_reflex_v3_experiments.md`, `r16_reflex_v3_research.md`,
`r16_reflex_v3_data_design.md`, `r16_reflex_v31_arch.md`, `r16_reflex_v31_confusion.md`,
`r16_reflex_v31_encoders.md`, `r16_reflex_v31_separation.md`, `r16_reflex_v31_replay.md`,
`r16_reflex_v31_test_design.md`, `r16_reflex_v31_loop_study.md`, `r16_reflex_v31_parakeet_errors.md`,
`r16_clean_labels.md`, `reflex_experiments.md`,
`reflex_week_study.md`, `r16_not_for_me.md`.
