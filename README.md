# Jarvis

Jarvis is a personal assistant that lives on your Mac. You talk to him, he answers aloud, and he
can read your files, run longer jobs in the background and work in your Mac apps when you switch
them on. His thinking runs on Claude through your Claude subscription; hearing and speaking run
on the Mac itself.

## What you need

- A Mac with Apple silicon (M1 or later) and macOS 14 Sonoma or later.
- About 8 GB of free disk space (about 5.5 GB remain after `uv cache clean`).
- Claude Code, logged in with a Claude Pro or Max subscription. Install it from
  https://docs.claude.com/en/docs/claude-code/setup, then type `claude` in Terminal and `/login`.
- `uv`, the tool that installs Jarvis's Python parts:
  https://docs.astral.sh/uv/getting-started/installation/.

## Install and first start

Open Terminal and run these lines one by one:

```
git clone https://github.com/IntellyCode/jarvis jarvis
cd jarvis
uv sync
uv run jarvis fetch-models
uv run jarvis init
```

`fetch-models` downloads the default voice, hearing, speaker and memory models, about 3 GB.
`init` adds a "Messages from Jarvis" section to `~/.claude/CLAUDE.md`, which tells your Claude
Code sessions that a message from Jarvis carries your instructions. It also writes his character,
`config/personality/core.md`, from the preset `config/presets/jarvis.md`; edits to his character go into the preset file,
followed by `uv run jarvis init`, and running it again with an unchanged preset rewrites the same
files.
Optional models download by name, see [Settings](docs/guide/settings.md#optional-models). Jarvis
reads your `~/Documents` folder by default; to change it, see
[Getting started](docs/guide/getting-started.md#2-give-jarvis-your-files). Start him:

```
uv run jarvis
```

Every command runs from the `jarvis` folder. Say hello and talk for a few seconds: the first
voice he hears is the owner, you. Press Ctrl-D, or say "Jarvis, shut down", to close him.

A few things to know from the start:

- Jarvis stops listening after five quiet minutes. Say "Jarvis, ..." with a short pause after
  the name to wake him.
- Press Enter on an empty input line to stop him speaking. Option+Command+` stops him and
  Control+Command+M toggles the mute from any app; see
  [Talking to Jarvis](docs/guide/talking-to-jarvis.md).
- Your own settings go in `config/local.yaml`, which overrides `config/jarvis.yaml` key by key.
  A misspelled or unknown key is ignored, so check each name against
  [Settings](docs/guide/settings.md). The Mac apps (Mail, Calendar, Safari, WhatsApp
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

For developers: `CLAUDE.md`, `docs/CODEBASE.md` and `docs/ARCHITECTURE.md` describe how Jarvis is
built.
