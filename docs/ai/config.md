# config: settings

**Owns.** `JarvisConfig`, one pydantic model per section of `config/jarvis.yaml` (the one source
of defaults). `config/local.yaml` (the owner's, gitignored, no secrets) merges key by key (D-298);
`--config` names another file. `SettingsModel.from_files` reads, merges and refuses; `MacMcpConfig`
loads through it too.

**Rules (D-584).** A setting is what one may want to set: a switch, path, device, voice, model,
sound, key, volume, a time he feels, a cost cap. Every other number is a constant beside its one
reader, with its unit; several readers import it from one owner. An unknown key stops the start; a
key in `REMOVED` gets a line and is ignored.

**Adding a setting.**
1. A field on the section's model in `config/`, described in its docstring.
2. Its default, with a short comment, in `config/jarvis.yaml`.
3. One row in `docs/guide/settings.md`: name, default, what it does.
4. Pass it from the builder in `app/` to its reader.
Removing one: give its key a sentence in `config/removed_keys.py`.

**Experimental.** `experimental` holds features under trial, one model per feature
(`experimental.interpretation`: `InterpretationConfig`). Its `at` is a local time of day; YAML
makes the number 1320 of an unquoted `22:00`, which the model reads as minutes after midnight.

**Sounds.** `listen.wake_sound` is `null` by default and takes any absolute path; `~` expands. A
path to a missing file plays no cue, and `Preflight.warnings` names it at start.

**Tests.** `tests/config/`: `test_settings_files.py` holds the refusals and checks that the guide
lists every setting once; the others test each model's validators on the shipped values.
