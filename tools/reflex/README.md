# Reflex data pipeline

Run each command under `uv run`. Every script takes `--data <data folder>` (default `data/`) and works in `<data>/reflex/v3/`.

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
rendering. `common.py` holds the 25 classes, their definitions and the SDK query. Steps 1, 2 and 4
call the model.
