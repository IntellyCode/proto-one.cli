# Jarvis, the whole in one reading

Jarvis is a personal assistant that runs on the owner's Mac. It listens through the microphone,
answers aloud or on screen, acts on the Mac through tools and remembers what it learns in files.
Small models on the Mac turn speech into text and text into speech. Claude does the thinking: one
Claude session, called **System 1**, is Jarvis's mind and voice.

This page shows how the parts fit. Each package under `src/jarvis/` has a dossier in
[docs/ai](ai/MAP.md), and the code and its docstrings hold the contracts.

## Words used here

- **Session:** one conversation with a Claude model, run by the Claude Code command line program
  that the Claude Agent SDK starts.
- **Tool:** a function a session may call, such as "list my calendar events".
- **Turn:** one thing the owner says, or one answer of Jarvis's.
- **Draft:** an answer System 1 starts while the owner may still go on talking.
- **Commit:** the moment the owner's turn counts as over. From then on the answer plays and its
  tools run.
- **Muted:** Jarvis has stopped following talk. His name, spoken to him, wakes him.
- **MCP:** the protocol by which a program offers tools to a Claude session.
- **Notice:** a piece of news that waits to be told: a finished job, a due reminder.

## The picture

```
              microphone                                    speaker
                  |                                            ^
      audio helper process (echo cancellation: removes Jarvis's own voice)
                  |                                            |
               [audio] --events--> [turns] --sentences--> [speech]
                                    |   ^
             what he said, stop     |   |  the answer, sentence by sentence
                                    v   |
    [notes] [personality] --prompt--> [brain] <--- [reflex]  (a short first phrase)
       ^                              |    ^
       |                        tools |    | notices
  [reflector] <--- turns --- [memory] |    +--- [agents] [sessions] [intentions]
                                      v
                [tools] [mac]   [sdk] ---> Claude
                (what may run)  (every session is opened here)

  [app] builds all of it and runs it    [ui] draws it from events    [bus] carries the events
  [config] settings    [machine] what differs by computer    [helpers] child processes
```

Three kinds of link join the packages.

- **Direct calls** on the fast path. `turns` calls `brain` and `speech`, so one place orders
  everything that reaches the speaker.
- **Events on a bus** (`EventBus`) for everything else: what the microphone heard, what a tool did,
  what an agent reports. The screen learns everything this way.
- **Files and database tables** between now and later. The background memory pass, called the
  **reflector**, writes files that System 1 reads when its next session opens.

Data that crosses a package boundary is a pydantic model in `contracts/`. The contracts that
`turns` and `audio` need from their neighbours are Python protocols in `contracts/ports/`, so tests
put fakes in their place.

## One spoken turn, from microphone to memory

1. **Hearing.** The audio helper plays and records in one callback and removes Jarvis's voice from
   the recording. `SpeechInput` detects speech (Silero VAD) and streams it to the recogniser
   (Parakeet), which gives partial transcripts while the owner talks. The word list (`lexicon`)
   corrects misheard names.
2. **A pause.** After `turns.start_silence_s` (0.4 s) of silence, `TurnController` sends the whole
   utterance to System 1 as a draft (`Responder.listen`).
3. **The draft.** System 1 writes on a copy (a *fork*) of its session. Words reach the room through
   one tool, `speak`; other text it writes stays silent. Its other tool calls wait at a gate until
   the turn commits. With `reflex.enabled`, a small classifier on the Mac also picks a fitting first
   phrase ("Yes, sir.").
4. **He goes on.** The session returns to the point before the draft, and the next pause sends the
   whole utterance again.
5. **Commit.** After `turns.commit_silence_s` (1.0 s) of silence, with a sentence or a tool call
   ready, the turn commits. A `ReplyTask` now owns the answer under one id.
6. **Speaking.** Each sentence goes to the text-to-speech engine as it arrives. The screen grows
   with the words as they sound.
7. **Interrupting.** A sound while nothing of the reply plays holds the reply and its next tool
   call; words then stop it, and a wordless sound such as a cough lets it go on. A voice over
   playing speech stops it. The session keeps what happened: the owner's words, the actions that
   finished and the speech he heard.
8. **The record.** The turns are written to the database. A small model writes one summary of the
   reply's tool calls; full tool output is never stored.
9. **Memory.** The reflector reads the new turns at a normal start, at each session handover and at
   quit. It is one Claude query without tools. It edits `MEMORY.md`, keeps one file per subject
   (a **thread**), writes skills and sets reminders.

A conversation lives in one session. Near 500,000 tokens (`responder.handover_at`) a background
step opens a new one, seeded with a summary and the latest turns word for word.

The table of what each event does in each state is in [ai/turns.md](ai/turns.md), and a test pins
it.

## One typed turn

Enter means *answer now*. A typed line stops whatever Jarvis is saying or preparing, skips the
draft and the pause, and is sent to System 1 at once. The answer is written on the screen. While
the owner is saying words, the line waits for his next pause, one query carries his words and the
line, and the answer is spoken. Enter on an empty line stops Jarvis. `jarvis --text` runs with
typed input alone and loads no speech models. `jarvis --transcription` runs the dictation key alone:
press, speak, press, and the text is pasted; Claude and the database stay closed. One of these
programs runs on a data folder at a time.

## News

Jarvis's agents, the owner's Claude Code sessions, due reminders and a reload publish a `Notice`,
each under its own key. `Notices` stores it and alone records whether System 1 has been told. A
waiting notice goes along with the owner's next words. When nobody is talking, Jarvis starts a turn
of its own for all that wait, and System 1 decides from what the owner asked whether to say it,
chime or keep it. News survives a failed query, spent usage and a restart. After a failed turn
Jarvis raises it again 60 s later (an assumed value).

With `experimental.interpretation` on, a background run at a set time of night, or when the owner
asks, writes interpretations on how he and Jarvis work together (`interpretation`): one Claude session picks
the subjects and one per subject writes, all of them read-only apart from their own interpretation. The end
of a run is a notice like any other.

Jarvis starts two kinds of helper work:

- **Agents** are Claude Code sessions Jarvis opens for one task each, such as reading many files.
  Each has an inbox: a message waits there until the agent takes it up.
- **The owner's own sessions** are listed, read, messaged and watched through `sessions`.

## What runs where

One Python process holds Jarvis. Its **event loop** (asyncio) runs the screen, the bus, the turn
timers and voice detection for each audio block. Slow work runs elsewhere.

| Where | What |
|---|---|
| thread `db` | every database statement |
| thread `stt` | speech to text |
| thread `tts` | speech synthesis |
| thread `embedder` | the model that compares meanings, for the reflex and for judging whether a sentence that names Jarvis speaks to him |
| thread `loop-watch` | writes all stacks to `data/logs/stalls.log` when the loop stands still for 5 s |
| short-lived worker threads | calendar access, file and book reading, other blocking calls |
| audio helper process | speaker, microphone, echo cancellation |
| hot key and badge processes | the global keys, the recording badge |
| one `claude` process per open session | System 1, a draft's fork, each agent, each one-off query |
| one `osascript` process per script | the scripted Mac apps |

`Helper` keeps a helper process alive and talks to it over stdin and stdout; audio samples travel
through shared memory.

**Start.** `app` builds the parts in order (core, tools, mind, voice), loads the slow ones side by
side and shows each on screen. Input opens once mind and voice are ready. A start guard stops with
one line per problem, such as a missing folder, a logged-out Claude or an API key in the
environment (Claude runs on the subscription login).

**Reload** (Ctrl+R or "reload"). Jarvis first checks that the code and settings on disk would
start, saves the conversation's state, and replaces its own process.

## The two permission modes

`claude.permissions` is `safe` (shipped) or `auto`. Every tool states what it does, its **act**:

| Act | Meaning | `safe` | `auto` |
|---|---|---|---|
| `LOOK` | reads, moves a view, keeps Jarvis's own memory and agents | served | runs |
| `CHANGE` | changes something the owner can change back | absent | runs |
| `JUDGED` | deletes, runs code, calls | absent | Claude Code's permission classifier judges it |
| `SEND` | goes out in the owner's name | absent | preview and one-time code, then the classifier |

What enforces each:

- **`ClaudeGateway`** reads the setting and builds each session: which built-in tools it holds,
  which Jarvis tools are served (`Toolset`), which run without asking. Under `safe` a session holds
  no shell, no file writing, no Chrome and no external MCP server.
- **`Access`** answers which paths are read and written. Reading is open inside `paths.wiki_dir`
  and the workspace, minus `access.deny_read`. Writing is open there under `auto` and closed under
  `safe`. The data folder is closed, apart from `data/workspace`.
- **`FolderPolicyHook`** asks `Access` before each file tool call, and the same rules are written
  into each session's settings file as deny rules of the command line program. A shell command is
  judged by the permission classifier and those deny rules.
- **`CommitGateHook`** holds System 1's tool calls until its turn commits.
- **`SendApproval`** makes each send two calls: the first returns the full preview and a code, the
  second sends after the owner's yes.
- **`ToolFence`** denies the send tools to agents.

Tools for long work apart from the owner (subagents, workflows, scheduling, worktrees) are closed to
every session. `jarvis-mac-mcp` serves the Mac tools to other MCP clients under the same `Access`
and `SendApproval`; the client's own permission settings decide what runs.

## What is kept on disk

Everything Jarvis writes about the owner is under `paths.data_dir` (`data/`).

| Path | Holds |
|---|---|
| `jarvis.db` | SQLite: conversations, turns, word corrections, tool summaries, reminders (*intentions*), notices, model runs, a key-value table |
| `memory/MEMORY.md` | what Jarvis knows about the owner, read whole at each session start |
| `memory/threads/open/`, `memory/threads/closed/` | one file per subject |
| `memory/interpretations/` | the experimental interpretations, in `open/`, `ready/` and `closed/`, and in `versions/` each file as it stood before a write replaced or moved it |
| `memory/skills.json`, `plugin/` | the skills the reflector keeps, and the owner's skills |
| `lexicon.yaml`, `lexicon_known.txt` | the owner's word corrections and protected spellings |
| `agents/agents.json` | each agent's task, state, inbox and report |
| `workspace/` | files Jarvis makes |
| `logs/` | `jarvis.log` (health), `debug.log` with `logging.debug` |
| `backups/` | database snapshots taken before an upgrade |
| `run/` | generated prompts and policies, the reload state |

Outside it: model weights in `models/` (Pocket TTS in the Hugging Face cache), and session
transcripts in Claude Code's projects folder. System 1 keeps one transcript there and deletes it
when the conversation ends.

`MEMORY.md`, the threads and the word list are plain files the owner can read and edit. Jarvis adds
corrections at the end of `lexicon.yaml` and leaves the rest as written.

**Upgrades.** The database carries a version number (now 20). At start, `Migrator` copies an older
file to `backups/`, checks the row counts, then runs one step per version, each in its own
transaction. The snapshot stays. A Jarvis that meets a newer file than it knows stops and leaves
it untouched.

**Settings.** Features under trial sit under `experimental`, each off as shipped; switched off, a
feature adds no tool, prompt text or background task. `config/jarvis.yaml` holds every default; `config/local.yaml` overrides it key by
key. An unknown key stops the start with a line naming the nearest one. A retired key is named and
ignored.

## What a computer must offer

`Machine` is a record of drivers. An empty field is a feature Jarvis runs without, and
`this_machine()` is the one place that asks which system this is. Drivers exist for macOS
(`machine/macos/`).

| Field | Used for | Without it |
|---|---|---|
| `recognizer` | speech to text | text mode only |
| `embedder` | judging a sentence that names Jarvis while muted, the reflex | a name counts as addressed, reflex off |
| `clipboard` | copying selected text, WhatsApp | those are off |
| `typer` | pasting transcriptions, Mail, screen tools | those are off |
| `keys` | global shortcuts | none |
| `badge` | the recording sign | transcription runs unseen |
| `permissions` | the permission report of `jarvis init` | the report is left out |

The Mac app tools in `mac/` use AppleScript and EventKit and belong to macOS.

## Measured

Each figure is from one M1 Pro unless its source says otherwise, at the date of that source.

| What | Figure | Source |
|---|---|---|
| query to first token of System 1, short turns | 0.67 to 0.81 s | BACKLOG H20, 2026-12-05 |
| query to first audio | 0.87 to 1.79 s | BACKLOG H20, 2026-12-05 |
| a session fork ready for a new draft | 0.33 to 0.39 s | D-492 |
| reflex judgement, median | 29 ms | D-568 |
| embedding of 4 / 25 / 120 words | 8.5 / 9.8 / 18.5 ms | D-559 |
| resident memory of one agent process | about 210 MiB | D-505 |

Local models together stay within 6 GB of memory.

## Where to start

| To add | Start at |
|---|---|
| a tool | an `Args` class, one method and one `Tool(...)` entry with its act; [ai/tools.md](ai/tools.md), [ai/mac.md](ai/mac.md). Give it a row in `tests/scenarios/test_permissions.py` |
| a Mac app | a folder `mac/<app>/` that declares an `App`, one line in `mac/apps.py`, a switch in `AutomationConfig` and `config/jarvis.yaml`; [ai/mac.md](ai/mac.md) |
| a driver for another system | one field of `Machine`, a file in `machine/<system>/`, a branch in `this_machine()`; [ai/machine.md](ai/machine.md) |
| a setting | a field in `config/`, its default in `config/jarvis.yaml`, a row in [guide/settings.md](guide/settings.md); [ai/config.md](ai/config.md) |
| a database version | `schema.sql`, `migrations/to_21.py`, `STEPS`, a test; [ai/memory.md](ai/memory.md) |
| a prompt | `config/prompts/`; `{include: name}` shares text, `PromptLibrary` assembles it; state what to do (`tests/personality/test_prompt_phrasing.py`) |

`uv run ruff check src tests` and `uv run pytest -q` check a change.
`uv run jarvis --text --data-dir <folder>` tries it on a data folder of its own.

## Why it is this way

The reasons, and the mistakes each choice answers, are in [decisions/](decisions/README.md): one file
per subject, indexed by number.
