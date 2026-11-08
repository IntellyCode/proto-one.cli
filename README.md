# Jarvis

Jarvis is a local voice companion for research. You talk to it in the terminal, it answers
aloud, and between conversations it reads the folder you gave it on its own, keeping short
memories of what it read and what you discussed. Its mind is Claude Opus, reached through the
Claude Agent SDK on your Claude Code subscription login; Claude Haiku gives it a fast voice for
the first words of a reply. Speech recognition, speech synthesis and turn-taking run locally on
the Mac. The camera is off in this stage. Jarvis only reads your folder and keeps all its own
state in `data/`.

## Requirements

- A Mac with Apple Silicon (M1 or later).
- macOS 14 Sonoma or later (tested on macOS 26.6).
- About 6 GB of free disk: the model weights in `models/` take 2.9 GB, the Pocket TTS voice in the
  Hugging Face cache (`~/.cache/huggingface`) 0.73 GB and the Python environment `.venv` 2.1 GB.
  The local models use up to 6 GB of RAM while Jarvis runs.
- `uv`, the Python package manager: https://docs.astral.sh/uv/getting-started/installation/.
  `uv` installs Python 3.13 itself (`uv python install 3.13`).
- Claude Code installed and logged in with a Pro or Max subscription: run `claude`, then `/login`
  (https://docs.claude.com/en/docs/claude-code/setup).
- `ANTHROPIC_API_KEY` absent from the shell, so Claude runs on the subscription login. Jarvis
  refuses to start while it is set.
- Terminal or iTerm2, with microphone access for that app.

## Install

```
git clone https://github.com/IntellyCode/jarvis jarvis
cd jarvis
uv sync
uv run jarvis fetch-models
uv run pytest -q
```

`fetch-models` downloads about 3.6 GB: `parakeet` (speech recognition), `smart-turn` (end of
turn), `embedder` (memory search) and `pocket-tts` (the voice). `uv run jarvis fetch-models
parakeet` fetches one; files already present are kept. Every command runs from the repository
root, where Jarvis finds `config/jarvis.yaml`.

## Point Jarvis at your folder

`config/jarvis.yaml` holds every default. Your own values go in `config/local.yaml`, which git
ignores. It holds only the keys that differ, and Jarvis merges it over the defaults key by key
when you pass it with `--config`:

```yaml
owner:
  name: Theo
paths:
  wiki_dir: /Users/<you>/Library/CloudStorage/Dropbox/<folder>/ResearchWikis
  wiki_sections: [AmbiguityWiki, PoliticalRiskWiki]
  folder_description: two research wikis on economic ambiguity and political risk
```

| Key | Meaning |
| --- | --- |
| `owner.name` | the name Jarvis calls you by; every prompt uses it |
| `paths.wiki_dir` | the folder Jarvis reads, read-only |
| `paths.wiki_sections` | the subfolders of `wiki_dir` whose `*.md` pages Jarvis reads |
| `paths.folder_description` | what the folder holds, in words; Jarvis says it when asked where it lives |

Then start Jarvis with the file:

```
uv run jarvis --config config/local.yaml
```

Other settings worth changing in the same file:

| Setting | Effect |
| --- | --- |
| `tts.voice` | the voice: a Pocket TTS voice name (default `stuart_bell`) or the path of a WAV file to clone |
| `audio.input_device`, `tts.output_device` | the microphone and speaker by device name or index; `null` uses the system default |
| `heartbeat.quiet_start`, `heartbeat.quiet_end` | the hours (default 23:00 to 08:00) when Jarvis reads nothing on its own |
| `ui.mode` | `plate` for the brain view (default), `lines` for the plain line interface |
| `time.timezone` | the timezone Jarvis reasons in; `null` uses the Mac's |

`config/personality/core.md` is Jarvis's character sheet; its owner edits it. `config/lexicon.yaml`
lists names and terms Jarvis spells right in what it hears; add your own there. The spend caps in
`budget.daily_usd` and the `*_budget_usd` keys stop runaway loops and sit far above normal use.

## Commands

```
usage: jarvis [-h] [--text] [--no-heartbeat] [--patient] [--config CONFIG]
              [--data-dir DATA_DIR]
              {fetch-models,calibrate} ...

A local voice assistant over a research wiki.

positional arguments:
  {fetch-models,calibrate}
    fetch-models        download the local model weights
    calibrate           fit the end-of-turn timing from the logged pauses

options:
  -h, --help            show this help message and exit
  --text                typed input, replies as text
  --no-heartbeat        run without the heartbeat
  --patient             wait longer before taking the turn
  --config CONFIG       YAML file overriding config/jarvis.yaml
  --data-dir DATA_DIR   directory of the database and logs
```

`uv run jarvis fetch-models [parakeet|smart-turn|embedder|pocket-tts ...]` fetches the named
models, all four without names. `uv run jarvis calibrate` fits the end-of-turn timing to your own
pauses once Jarvis has logged 150 of them with 20 resumed ones, and prints how the fitted timing
replays on them; with fewer it prints the counts and leaves the timing as it is. `--patient` waits 3 seconds
of silence before taking the turn and records each pause's audio, which gives calibration clean
examples. `--no-heartbeat` leaves out Jarvis's own reading between conversations.

`--text` runs the same mind with typed input and written replies, without microphone or voice.
It still needs the Parakeet weights, since the lexicon reads Parakeet's vocabulary.

## First run

Start Jarvis in Terminal or iTerm2 from the repository root:

```
uv run jarvis --config config/local.yaml
```

On the first start macOS asks for microphone access for the terminal app. Grant it, or turn it on
in System Settings > Privacy & Security > Microphone, then quit and reopen the terminal app.

Speak normally; Jarvis answers when you finish. A short first line comes at once, then the
answer. On a hard question Jarvis may think aloud in a few short asides before it answers, and a
research question starts a background task whose answer Jarvis tells you when it is ready. The
microphone is muted while Jarvis speaks, so words said over its voice are lost; press Enter on an
empty input line to stop it. Ctrl-D quits and saves the conversation to memory, which takes up to
two minutes; the screen counts the passes as they finish and closes with one line.

## The brain view

The brain view is a drawing of a system-on-chip die whose blocks are Jarvis's functions. The top
bar holds the view tabs, the turn state (idle, listening, holding, thinking, speaking), the date
and time, and today's Claude spend. Below every view sit the live line, which shows what Jarvis
hears while you speak and the clause it is saying while it speaks, and the input line, where
anything you type goes.

| Block | Function | Opens |
| --- | --- | --- |
| P-CORES | the mind | Agents |
| GPU | background research tasks | Agents |
| ADC | hearing | Transcript |
| DAC | the voice | Transcript |
| SYSTEM CACHE, LPDDR PHY | memory | Memory |
| PMU | the passes that consolidate memory | Memory |
| ENCLAVE | the evolving character | Self |
| PLL | the heartbeat, Jarvis's own reading | Pulse |
| ISP | the camera, dormant | Pulse |

Mouse: click a tab to open its view, a block or its caption to open the block's view, and the
spend in the top bar to open the Ledger of Claude usage.

| Key | Action |
| --- | --- |
| Enter | send the typed line; on an empty line, stop Jarvis speaking |
| Esc | move focus between the input line and the current view |
| ← → | change view while the input line is focused and empty |
| arrows, Enter | on the die, with the die focused: move between blocks, open one |
| Ctrl-T, Ctrl-B, Ctrl-L | open the Transcript, the Brain, the Ledger |
| Ctrl-D or Ctrl-C | quit and save the conversation |

A printable key pressed in a view goes to the input line. The Transcript view holds the whole
session; Jarvis's quick first line appears dim before its reply. A terminal that is no TTY, or
`ui.mode: lines`, gets the line interface: the transcript above a prompt, a dim live line, a status
line below, Enter to send, an empty Enter to stop speech, Ctrl-D to quit.

## Where things live

| Path | Content |
| --- | --- |
| `data/jarvis.db` | conversations, memories, lexicon, character, task and usage records |
| `data/logs/jarvis.log` | the log, rotated at 10 MB, 7 files kept |
| `data/logs/native.log` | what native libraries print while the interface runs, and interface crash traces |
| `data/run/` | generated system prompts and the working folders of Claude sessions |
| `data/personality/traits.md` | Jarvis's current traits; a hand edit there is read back nightly and outranks evolution |
| `data/backups/` | the snapshot taken before a schema migration |
| `data/pause_audio/`, `data/turn_calibration.json` | pause recordings and the fitted end-of-turn timing |
| `models/` | local model weights |

`--data-dir` moves everything under `data/`. Outside the repository Jarvis writes only to the
Hugging Face cache (`~/.cache/huggingface`), the Pocket TTS cache (`~/.cache/pocket_tts`) and the
Claude CLI's own login folder (`~/.claude`, `~/.claude.json`).

## Troubleshooting

Jarvis checks its environment at start and prints one line per problem, beginning `jarvis:`.

| Message | Fix |
| --- | --- |
| `ANTHROPIC_API_KEY is set; unset it so Claude runs on the subscription login` | remove the variable from the shell (`unset ANTHROPIC_API_KEY`) and from the file that sets it |
| `wiki directory <path> is missing` | set `paths.wiki_dir` in `config/local.yaml` to a folder that exists, and pass `--config config/local.yaml` |
| `<location> <path> lies inside the read-only wiki <wiki>` | move that location (usually `--data-dir` or `paths.data_dir`) outside the folder |
| `<location> <path> contains the read-only wiki <wiki>` | the folder sits inside a Jarvis location; choose a `paths.data_dir` or `paths.models_dir` beside it |
| `symlink <path> resolves to <target>, outside <data> and <models>` | replace the symlink under `data/` or `models/` with the real file or folder |
| `file <path> has a second hard link` | replace the hard-linked file under `data/` or `models/` with a copy |
| `data directory <path> is unwritable` | choose a `--data-dir` your user can write |
| ``<path> is missing; run `jarvis fetch-models` `` | run `uv run jarvis fetch-models` |

Jarvis hears nothing: check the microphone permission of the terminal app and
`audio.input_device`. A Claude login error: run `claude` and `/login`. The interface closed with
an error: the final line names `data/logs/jarvis.log`, and native output and crash traces are in
`data/logs/native.log`. In PyCharm, run Jarvis in the Terminal tool window; the Run window has no
interactive terminal.

## Ideas and next steps

`docs/BACKLOG.md` lists every idea waiting for a later round; `research/PROGRESS.md` ends with
where work stands.

## For agents

Read `CLAUDE.md` first, then `docs/CODEBASE.md` (the package map, the turn path, the event bus,
the conventions) and the last section of `research/PROGRESS.md`. Commands, from the repository
root:

```
uv sync
uv run jarvis fetch-models
uv run ruff check src tests
uv run pytest -q
uv run pytest -q -m sdk
uv run jarvis --text --no-heartbeat --config config/local.yaml
```

`uv run pytest -q` deselects the markers `models` (needs downloaded weights) and `sdk` (live Claude
calls); `-m sdk` and `-m models` run them. Work counts as done when ruff is clean and the suite is
green.

Invariants:

- The folder at `paths.wiki_dir` is read-only. Every write goes under `data/` (or `--data-dir`),
  `models/`, the model caches and the Claude login folder; preflight refuses a write location
  inside the folder.
- Every Claude session opens through `ClientFactory` with `strict_mcp_config=True`,
  `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `setting_sources=[]`, `--no-session-persistence`, absolute
  paths for the system prompt and working directory, and the wiki confinement hook on every read
  tool.
- Claude is the only language model; local models do perception and speech only.
- Python packages come in through `uv add` and `uv sync` only.
- `.env` files, shell rc files, `~/.ssh` and the Keychain stay unread and untouched;
  `ANTHROPIC_API_KEY` stays unset.
- `config/local.yaml`, `.env`, `data/`, `models/`, `research/papers/` and
  `research/voice_samples/` stay out of git.
- The camera stays off: the command line offers no way to start it.
- launchd, shell configuration and system settings stay untouched.
- The owner commits; agents run no `git commit` or `git push`.

## Further reading

- `docs/CODEBASE.md` maps the code for a session that continues the project.
- `docs/ARCHITECTURE.md` describes the system and its contracts.
- `docs/DECISIONS.md` records the architecture and machine-level decisions.
- `research/notes/` holds the research behind them.
