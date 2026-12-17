# Reflex data pipeline

Run each command under `uv run`. Every script takes `--data <data folder>` (default `data/`).
The v3 scripts work in `<data>/reflex/v3/`.

1. `python -m tools.reflex.build_real --owner <first name>` builds `real.jsonl`, the owner's turns
   and drafts with the previous line, from `jarvis.db`, `logs/debug*.log` and the three v2 files
   `<data>/reflex/{real.jsonl,real.v1.jsonl,votes_real.json}`. The owner's first name is required
   for the owner's rows. It writes `teacher_system_v3.md`, `live_votes.json` and `ctx_votes.json`
   (cached votes), and applies `<data>/reflex/v3/hand_labels.json` (`{"<row id>": "<class>"}`), the
   record of hand decisions.
2. `python -m tools.reflex.generate [--parallel N]` runs the calls of
   `briefs/manifest.json` through Haiku into `synth_raw.jsonl` and `gen.log`; a rerun resumes.
3. `python -m tools.reflex.validate dedup` writes `synth_dedup.jsonl` and
   `synth_stats.json` (names masked as `{A}`, duplicates and rows equal to a real row dropped).
4. `python -m tools.reflex.validate votes` appends blind Sonnet votes to
   `synth_votes.jsonl`.
5. `python -m tools.reflex.validate build` applies the decision rule and writes
   `synth.jsonl` (with STT variants) and `synth_stats.json`. It applies
   `<data>/reflex/v3/synth_hand_fixes.json` (`{"fixes": [{"id", "from", "to", "why"}]}`) when the
   file is present; a fixed row keeps its earlier label as `label_hand`.
6. `python -m tools.reflex.drafts_cut` writes `synth_cut.jsonl`, one unfinished prefix per
   long speaking row of `synth.jsonl`.

`rows.py` holds the row schema and the fill of `{A}` and `{U}` that the trainer applies before
rendering. `common.py` holds the 26 classes, their definitions and the SDK query. Steps 1, 2 and 4
call the model.

## Reflex v3.1 steps

They run after step 6 of the v3 pipeline as modules of `tools/reflex/` and take `--data` like the
v3 scripts. They read `<data>/reflex/v3/` and work in `<data>/reflex/v31/`. They add the class
`silence_backchannel` (family silence; 26 classes in all). Each prompt of `briefs/` they use is
copied into the folder they write to before the query runs.

1. `v31_vote` writes `votes.jsonl`: three blind Sonnet rounds (`briefs/teacher_system.md`) on
   the synthetic rows of the backchannel and short-answer traps and on the real rows of one to six
   words.
2. `v31_topup gen`, `dedup`, `votes` generate the backchannel top-up from
   `briefs/24_backchannel_silence.md` (`manifest_v31.json`), drop its copies of v3 rows and vote
   on it.
3. `v31_build` writes `synth.jsonl`, `synth_cut.jsonl` and `real.jsonl` of `v31/`: the v3 rows
   relabelled by the majority of the votes, the speech-to-text rows following their clean source,
   the top-up appended, and `build_summary.json`.
4. `v31_sharp real` and `v31_sharp synth` write `sharp_real_votes.jsonl` and
   `sharp_synth_votes.jsonl`: blind votes with `briefs/teacher_sharp.md` on the rows of the eight
   confused class pairs.
5. `v31_sharp_synth` writes `synth_sharp.jsonl`, `v31_sharp_real` writes `real_sharp.jsonl`: the
   boundary relabel.
6. The independent test set, in `<data>/reflex/v31_test/`, from `briefs/test/`
   (`manifest.json`). `v31_test_generate` writes `test_raw.jsonl` through Haiku;
   `v31_test_validate dedup`, `votes`, `decide` write `test_dedup.jsonl`, `test_votes.jsonl` and
   `test_valid.jsonl`; `v31_test_novelty exact`, `embed`, `cut`, `judge` drop the rows that copy
   `v31/synth.jsonl` and `v31/synth_cut.jsonl` and write `test_novel.jsonl`; `v31_test_stt` writes
   `test.jsonl`, the novel rows beside their speech-to-text copies, with `stats.json` collecting
   the counts of every step.
7. `v31_twins gen`, `dedup`, `votes`, `build` write `synth_twins.jsonl` from
   `briefs/25_twins.md` (`manifest_twins.json`): contrastive pairs of near-identical words with
   different classes; `dedup` drops rows that match `test.jsonl`.
8. `v31_longs gen`, `dedup`, `votes`, `build` write `synth_long.jsonl` from
   `briefs/26_long_turns.md` (`manifest_long.json`): spoken turns of 41 to 300 words, at most
   1,500 rows.

`python -m tools.train_reflex` reads `synth_sharp.jsonl`, `synth_cut.jsonl`, `synth_twins.jsonl`,
`synth_long.jsonl` and `real_sharp.jsonl` of `v31/`.
