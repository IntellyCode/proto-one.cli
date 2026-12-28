# config: settings

**Owns.** `JarvisConfig`, one pydantic model per section of `config/jarvis.yaml` (the one source
of defaults), with required fields. `config/local.yaml` (the owner's, gitignored, no secrets,
readable) merges key by key (D-298); `--config` names another file. Caps live here, each at least
ten times its measured normal cost (D-040), with their basis in `tests/config/test_jarvis_config.py`.

**Sounds.** `listen.wake_sound` is `null` by default and takes any absolute path; `~` expands. A
path to a missing file plays no cue, and `Preflight.warnings` names it at start.

**Who reads what.** `paths`, `access`, `claude`, `audio`, `listen`, `speech`, `tts`, `turns`,
`reflex`, `responder`, `automation`, `memory`, `memory_file`, `lexicon`, `skills`, `agents`,
`logging`, `budget`, `usage`, `ui`, `time`: `docs/ARCHITECTURE.md` and the builders of `app/` name
each reader.

**Tests.** `tests/config/` (11 files) load the real `config/jarvis.yaml`.
