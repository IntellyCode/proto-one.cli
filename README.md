# Jarvis

Jarvis is a personal assistant that lives on your Mac. You talk to him, he answers aloud, and he
can read your files, work in your Mac apps when you switch them on, and hand longer jobs to
Claude Code. His thinking runs on Claude through your Claude subscription; hearing and speaking run
on the Mac itself.

## What you need

- A Mac with Apple silicon (M1 or later) and macOS 14 Sonoma or later.
- About 8 GB of free disk space (about 5.5 GB remain after `uv cache clean`).
- Claude Code, logged in with a Claude Pro or Max subscription. Install it from
  https://docs.claude.com/en/docs/claude-code/setup, then type `claude` in Terminal and `/login`.
- `uv`, the tool that installs Jarvis's Python parts, Python 3.13 or later included:
  https://docs.astral.sh/uv/getting-started/installation/.

## Install and first start

Open Terminal and run these lines one by one:

```
git clone https://github.com/IntellyCode/proto-one.cli jarvis
cd jarvis
uv sync
uv run jarvis init
uv run jarvis fetch-models
uv run jarvis
```

`init` prepares everything Jarvis keeps: it creates the `data/` folders and your skills plugin
`data/plugin/` (`skills.owner_plugin_dir`), asks `May I add a short section to ~/.claude/CLAUDE.md
so your Claude Code sessions know Jarvis can message them? [y/N]` (the section tells them that a
message from Jarvis carries your instructions; a run without a terminal skips it and prints the
flag `--claude-md-section` that adds it without asking), names his
character, the preset `config/presets/<personality.preset>.md`, and checks the
models, the bundled skills in `plugin/` and the macOS permissions of the switched-on features. It prints one line per step and
ends with the next command. A second run changes nothing and says so. Edits to his character go
into the preset file, which he reads at each new session.

`uv run jarvis --transcription` runs the transcription key alone: speak and paste, without Claude.

To start Jarvis from any folder with plain `jarvis`, run `uv run jarvis install-command` once. It
writes `~/.local/bin/jarvis`, a two-line launcher that runs `uv run --project <this clone> jarvis`
with your arguments, so every start uses this clone's environment, configuration and `data/`, and
relative paths you type keep meaning the folder you are in. `--path FILE` puts the launcher
elsewhere; a different program already at that path stays untouched and the command says so.
`~/.local/bin` is on the PATH where uv and Claude Code are installed; elsewhere, add it.

Skills load from two plugin folders. The built-in `plugin/` in the repository holds Jarvis's own
skills. Your plugin folder, `data/plugin/` by default, holds your skills in its `skills/` folder.
To use skills you already have, set `skills.owner_plugin_dir` in `config/local.yaml` to the plugin
root of your skills folder, a folder that holds `skills/`. The reflector creates and edits
skills in that folder: it changes only skills Jarvis created, your own skills change on your
explicit instruction, and a git repository around the folder keeps the history of every change.
`fetch-models` downloads the default voice, hearing and memory models; `uv run jarvis fetch-models
--list` shows what is present and what would download. Optional models download by name, see
[Settings](docs/guide/settings.md#optional-models). Jarvis reads your `~/Documents` folder by
default; to change it, see
[Getting started](docs/guide/getting-started.md#2-give-jarvis-your-files).

### Upgrading from an earlier Jarvis

Five steps, described in
[Getting started](docs/guide/getting-started.md#upgrading-from-an-earlier-jarvis): quit Jarvis,
pull `main`, `uv sync`, `uv run jarvis init` and `fetch-models`, then start him.

Every command runs from the `jarvis` folder. Say hello: every voice he hears is the owner's,
yours. Press Ctrl-D, or say "Jarvis, shut down", to close him.

A few things to know from the start:

- Jarvis stops listening after five quiet minutes. Say "Jarvis, ..." to wake him.
- He starts in `safe` mode and only reads. `claude.permissions: auto` lets him change and send
  things.
- When you stop him, he learns which words you heard.
- A typed line with Enter is answered now. Enter on an empty line stops him. Option+Command+` stops him and
  Control+Command+M toggles the mute from any app; see
  [Talking to Jarvis](docs/guide/talking-to-jarvis.md).
- Your own settings go in `config/local.yaml`, which overrides `config/jarvis.yaml` key by key.
  A misspelled or unknown key stops the start with a line naming
  the closest one; [Settings](docs/guide/settings.md) lists them. The Mac apps (Mail, Calendar, Safari, WhatsApp
  and more) each have a switch there, off at the start.

## The guide

- [Getting started](docs/guide/getting-started.md): install, the macOS permission prompts, and
  how to give Jarvis your files.
- [Talking to Jarvis](docs/guide/talking-to-jarvis.md): waking him, muting him, typing,
  interrupting.
- [Features](docs/guide/features.md): every feature, what to say, and the switch and macOS
  permission it needs.
- [Safety and access](docs/guide/features.md#safety-and-access): what Jarvis reads and writes,
  what waits for your yes, and what stays on your Mac.
- [Settings](docs/guide/settings.md): the settings you can change.

For developers: `docs/ai/MAP.md` and `docs/ARCHITECTURE.md` describe how Jarvis is built.

## Licence

Jarvis is free software under the GNU General Public License, version 3; see [LICENSE](LICENSE).
