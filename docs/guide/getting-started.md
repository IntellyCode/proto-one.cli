# Getting started

This page takes you from a fresh Mac to a first conversation, step by step.

## 1. Install

You need Claude Code logged in with a Claude Pro or Max subscription, and `uv`. The links are in
the [README](../../README.md).

Open Terminal and run:

```
git clone https://github.com/IntellyCode/jarvis jarvis
cd jarvis
uv sync
uv run jarvis fetch-models
uv run jarvis init
```

`init` adds a "Messages from Jarvis" section to `~/.claude/CLAUDE.md`, which tells your Claude
Code sessions that a message from Jarvis carries your instructions; `--claude-md PATH` names
another file. It then writes Jarvis's character, `config/personality/core.md`, from the preset
`config/presets/jarvis.md` (`--preset FILE` names another), with the probe set that checks his
character against it, teaches him the usual mishearings of his name, and reads his starting
traits from the essay. The probe set and the traits take about a minute of Claude the first time.
Edits to his character go into the preset file, followed by `uv run jarvis init`, which
rewrites `core.md` from the preset; running it again with an unchanged preset rewrites the same
files and changes nothing else. Jarvis starts once `core.md`
exists; until then he asks you to run `init`.

`fetch-models` downloads the default models for hearing, speaking, recognising voices and
memory, about 3 GB. It takes a while. The optional models download by name; see
[Settings](settings.md#optional-models). If it
stops halfway, run it again; it keeps what it already has.

Jarvis uses your Claude subscription login. If your Terminal has the variable
`ANTHROPIC_API_KEY` set, Jarvis tells you so and closes. Remove it with `unset ANTHROPIC_API_KEY`
and from the file that sets it.

## 2. Give Jarvis your files

Jarvis reads files inside one folder, his root folder. Everything below that folder is open to
him for reading: the folder itself, every subfolder, every file. Between conversations he also
reads in it on his own and remembers what he found.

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

Then, when you ask for a job, name the folder he may change: "Jarvis, sort the notes in my
Projects folder into one file per month. You may change files in Projects." He works only in
the folders you name for that job, and the job reads everything else as before. A job that
writes always needs your own words; a job Jarvis starts himself stays read-only.

The folders you name lie inside the root folder. To let jobs work in a folder outside it, add it
as a trusted folder:

```yaml
workers:
  trusted_folders: [/Users/your-name/Code]
```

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

Say hello and talk for a few seconds. The first voice Jarvis hears for about six seconds becomes
the owner, and that is you. Tell him your name, for example "I'm Anna", and he uses it from then
on.

To close Jarvis, press Ctrl-D or ask him to shut down. He saves the conversation to memory
before he closes, which takes up to two minutes.

## 4. The macOS permission prompts

macOS asks before Jarvis uses a part of your Mac. The permission goes to the app Jarvis runs
in, usually Terminal. Click Allow when the prompt appears. If you clicked Don't Allow, turn it
on in System Settings, Privacy & Security, then quit Terminal and open it again.

| Permission | Where in Privacy & Security | What it is for |
| --- | --- | --- |
| Microphone | Microphone | hearing you; asked at the first start |
| Automation | Automation | Mail, Music, Spotify, Safari, Reminders, Pages, Keynote and Numbers |
| Calendars, Reminders | Calendars, Reminders | reading and adding events and reminders |
| Accessibility | Accessibility | typing where your cursor is, WhatsApp, and writing in Mail |
| Screen Recording | Screen & System Audio Recording | looking at your screen |
| Full Disk Access | Full Disk Access | reading your Safari bookmarks |

You only meet the prompts for the features you switch on. [Features](features.md) lists what
each one asks for. When a permission is missing, Jarvis
tells you which one and where to turn it on.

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

Jarvis removes his own voice from what the microphone hears, on any microphone and speaker,
and leaves the volume of your music and calls as it is. If Jarvis hears nothing, check the Microphone permission of Terminal. If Claude refuses to
answer, type `claude` in Terminal and `/login`. The log is in `data/logs/jarvis.log`.
