# Getting started

This page takes you from a fresh Mac to a first conversation, step by step.

## 1. Install

You need Claude Code logged in with a Claude Pro or Max subscription, and `uv`. The links are in
the [README](../../README.md). Jarvis runs on Python 3.13 or later; `uv sync` installs it.

Jarvis uses the Claude Code login in `~/.claude`. A login in another folder is named in
`claude.config_dir` in `config/local.yaml`, or in the environment variable `CLAUDE_CONFIG_DIR`.

Open Terminal and run:

```
git clone https://github.com/IntellyCode/jarvis jarvis
cd jarvis
uv sync
uv run jarvis init
uv run jarvis fetch-models
uv run jarvis
```

To start Jarvis from any folder with plain `jarvis`, run `uv run jarvis install-command` once. It
writes `~/.local/bin/jarvis`, a two-line launcher that runs `uv run --project <this clone> jarvis`
with your arguments, so every start uses this clone's environment, configuration and `data/`, and
relative paths you type keep meaning the folder you are in. `--path FILE` puts the launcher
elsewhere; a different program already at that path stays untouched and the command says so.
`~/.local/bin` is on the PATH where uv and Claude Code are installed; elsewhere, add it.

`init` runs these steps and prints one line for each:

1. It asks `May I add a short section to ~/.claude/CLAUDE.md so your Claude Code sessions know
   Jarvis can message them? [y/N]`. The "Messages from Jarvis" section tells your Claude Code
   sessions that a message from Jarvis carries your instructions. Yes adds it once and never
   rewrites it; no or an empty answer skips it and says so. A run without a terminal skips it
   and prints the flag `--claude-md-section`, which adds the section without asking. A file that
   holds the section is reported without a question. `--claude-md PATH` names another file; a
   scratch file keeps the section out of `~/.claude`.
2. It creates the folders Jarvis keeps: `data/`, `data/backups/`, `data/memory/` and your skills
   plugin `data/plugin/` with `skills/` and a manifest named `owner`
   (`skills.owner_plugin_dir`, which `--data-dir` moves along with the data folder).
3. With a database from an earlier Jarvis in `data/`, it copies the database and the memory files
   to `data/backups/pre-lean-<YYYYMMDD-HHMMSS>/`, once, and reports the owner's name stored in the
   database; Jarvis keeps that name.
4. It checks the character preset that `personality.preset` names in `config/jarvis.yaml`
   (`jarvis` by default), `config/presets/jarvis.md`. Edits to his character go into that preset
   file; Jarvis reads it at each session.
5. With a database from an earlier Jarvis and no `data/memory/MEMORY.md`, it writes that file from
   the old memories through one Claude call. An existing `MEMORY.md` stays as it is.
6. It lists the missing models, checks the bundled skills in `plugin/` and lists the macOS
   permissions the terminal still lacks for the features switched on in `config/local.yaml`
   (see [section 4](#4-the-macos-permission-prompts)).

The last two lines say "Init finished." or "Nothing changed.", then "Next: run `uv run jarvis
fetch-models`, then `uv run jarvis`." while models are missing, or "Next: run `uv run jarvis`."
once they are present. A second run changes nothing.

`uv run jarvis init --data-dir PATH` runs every step against the data folder `PATH`, the same
option `jarvis` takes. Jarvis starts without `init` aswell; while a folder, backup or memory step is pending he prints one line naming `jarvis init` and
starts. A missing preset file stops the start with a pointer to `personality.preset`. A fresh install without an
earlier database writes a small `data/memory/MEMORY.md` at its first start, from what Jarvis
learns in the conversation.

### Upgrading from the earlier Jarvis

Pull `main` in the clone, then run `uv sync`, `uv run jarvis init`, `uv run jarvis fetch-models`
and `uv run jarvis`. Your `data/` folder stays in place: step 3 backs it up, step 5 builds
`MEMORY.md` from the old memories, and your name and conversations stay in the database. Skills
Jarvis learns go to `data/plugin/skills/`; the two skills the memory pass reads,
`landau-thinking` and `skill-template`, come with Jarvis in the built-in `plugin/`. To keep
using your own skills folder, set `skills.owner_plugin_dir` to its plugin root (a folder holding
`skills/`).

`fetch-models` downloads the default models, named `parakeet` (hearing), `embedder` (the turn
log's search) and `pocket-tts` (speaking); the optional `qwen` voice downloads by name, see
[Settings](settings.md#optional-models). Parakeet, the embedder and Qwen land in `models/` in the
repository. Pocket TTS lands outside the repository, in `~/.cache/huggingface/hub` and
`~/.cache/pocket_tts`. The download takes a while. `uv run jarvis fetch-models --list` prints
each model's state, folder and source, and downloads nothing. If it stops halfway, run it again;
it keeps what it already has.

Jarvis uses your Claude subscription login. If your Terminal has the variable
`ANTHROPIC_API_KEY` set, Jarvis tells you so and closes. Remove it with `unset ANTHROPIC_API_KEY`
and from the file that sets it.

## 2. Give Jarvis your files

Jarvis reads files inside one folder, his root folder. Everything below that folder is open to
him for reading: the folder itself, every subfolder, every file.

You choose the root folder in a small file of your own settings, `config/local.yaml`. Jarvis
loads it by itself at every start, on top of the defaults in `config/jarvis.yaml`, key by key. You write in
it only what you want different. A misspelled or unknown key is ignored, so check each name
against [Settings](settings.md).

Create the file in the `jarvis` folder:

```
open -e config/local.yaml
```

If TextEdit says the file is missing, create it with `touch config/local.yaml` and run the line
again. Paste this in and change the path to your folder:

```yaml
paths:
  wiki_dir: /Users/your-name/Documents
```

Without this setting Jarvis reads `~/Documents`. The path is a full path beginning with `/Users/`
or with `~`, which means your home folder: `~/Documents`, or `~` alone for the whole home folder.
Save the file and start Jarvis again.

A tip for finding a path: drag the folder from Finder into the Terminal window. Terminal types
its full path for you.

### Folders Jarvis keeps closed

Some places stay closed even inside the root folder: your passwords and keys (`~/.ssh`,
`~/.aws`, `~/.gnupg`, the Keychain), `.env` files and the shell settings files. This list is
`access.deny_read` in `config/jarvis.yaml`.

To keep one more folder private, copy the whole list into `config/local.yaml` and add your
folder at the end. Your list replaces the default list, so the copy keeps the defaults closed
too. `~` means your home folder and `**` means "everything inside":

```yaml
access:
  deny_read: ["~/.ssh/**", "~/.aws/**", "~/.gnupg/**", "~/Library/Keychains/**", "**/.env",
              "**/.env.*", "~/.netrc", "~/.config/gh/**", "~/.docker/config.json", "~/.zshrc",
              "~/.bashrc", "~/.bash_profile", "~/.zprofile",
              "~/Documents/Private/**"]
```

### Letting Jarvis change files

By default Jarvis only reads. To let him change files, switch on writing in
`config/local.yaml`:

```yaml
claude:
  permissions: auto
```

He then writes anywhere in his root folder outside the deny list.

### A complete example

```yaml
paths:
  wiki_dir: /Users/your-name/Documents
claude:
  permissions: auto
automation:
  calendar: true
  mail: true
```

The last two lines switch on Calendar and Mail. [Settings](settings.md) lists the rest.

## 3. First start

From the `jarvis` folder:

```
uv run jarvis
```

The screen fills in as each part of Jarvis loads. Once the input line appears at the bottom, he
listens.

Say hello. Every voice Jarvis hears is the owner's, and that is you.

To close Jarvis, press Ctrl-D or ask him to shut down.

## 4. The macOS permission prompts

macOS asks before Jarvis uses a part of your Mac. The permission goes to the app Jarvis runs
in, usually Terminal. Click Allow when the prompt appears. If you clicked Don't Allow, turn it
on in System Settings, Privacy & Security, then quit Terminal and open it again.

| Permission | Where in Privacy & Security | What it is for |
| --- | --- | --- |
| Microphone | Microphone | hearing you; asked at the first start |
| Automation | Automation | Mail, Music, Spotify, Safari, Reminders, Pages, Keynote and Numbers |
| Calendars, Reminders | Calendars, Reminders | reading and adding events and reminders |
| Accessibility | Accessibility | typing where your cursor is (`automation.screen`), the paste of a transcription (a bound `transcribe` key), WhatsApp, and writing in Mail |
| Screen Recording | Screen & System Audio Recording | looking at your screen (`look_at_screen`, `automation.screen`) |
| Full Disk Access | Full Disk Access | reading your Safari bookmarks |

You only meet the prompts for the features you switch on, and `jarvis init` reports a permission
only for those: Accessibility for `automation.screen` and the transcribe key, Screen Recording for
`automation.screen`, Calendars and Reminders for `automation.calendar`, and, for Automation, the
apps of each app switch. [Features](features.md) lists what each one asks for. When a permission
is missing, Jarvis tells you which one and where to turn it on.

Safari needs one more switch in Safari itself: "Allow JavaScript from Apple Events". The Develop menu holding it
appears once Safari, Settings, Advanced, "Show features for web developers" is on; the switch
sits in the Develop menu, or in Settings, Developer in recent Safari versions.

## When something goes wrong

Jarvis checks everything at start and prints one line per problem, beginning `jarvis:`.

| Message | What to do |
| --- | --- |
| `ANTHROPIC_API_KEY is set; ...` | run `unset ANTHROPIC_API_KEY` and remove it from the file that sets it |
| `the folder Jarvis reads, <path>, is missing` | set `paths.wiki_dir` in `config/local.yaml` to a folder that exists |
| `<path> is missing; run uv run jarvis fetch-models` | run `uv run jarvis fetch-models` |
| `the Qwen speech model <path> is missing ...` | run `uv run jarvis fetch-models qwen` |
| `Claude is logged out; ...` | run `claude` in a terminal and log in |
| `data directory <path> is unwritable` | start Jarvis from a folder you own |
| `the character essay <path> is missing; ...` | run `uv run jarvis init` |
| `symlink <path> resolves to <path>, outside ...` | replace the link under `data/` or `models/` with the real folder, or point it inside them |
| `file <path> has a second hard link` | copy the file over itself to break the link, or remove the other link |
| `the Pocket voice '<name>' is missing ...` | set `tts.voice` to a name the message lists |
| `the Qwen voice '<name>' is missing ...` | put `<name>.wav` and `<name>.txt` into `config/voices`, or set `tts.qwen_voice` to a voice the message lists |

Jarvis removes his own voice from what the microphone hears, on any microphone and speaker,
and leaves the volume of your music and calls as it is. If Jarvis hears nothing, check the Microphone permission of Terminal. If Claude refuses to
answer, type `claude` in Terminal and `/login`. The health log is `data/logs/jarvis.log`; with `logging.debug` on, `data/logs/debug.log` holds the detail.
