# Map of Jarvis, for an AI contributor

Jarvis is one Claude session (System 1, Sonnet) that hears the owner through local models, speaks
through local TTS, acts on the Mac through tools, and remembers through files a background pass
writes. About 47k lines of source and 54k of tests, in 27 packages under `src/jarvis/`. Each package
exports one composing class from its `__init__.py`; one class per file.

**Before touching a package, read its dossier here. A commit that changes a package updates its
dossier.** A dossier says what the package owns, its contracts, the decisions in force (by D-id, indexed
in `docs/decisions/README.md`), the mistakes made there, where its complexity leaks, and the tests that guard
it. Flows follow a chain across packages. `docs/ARCHITECTURE.md` shows the whole; the code and its
docstrings hold the contracts.

Evidence files named in the dossiers (`r14_ui_bugs.md` and the like, `research/notes/`,
`research/repos/`) and commit ids belong to the private development record.

## The packages, by layer

Hearing and speaking (local models, realtime):
- [audio](audio.md) `SpeechInput`: microphone, echo cancellation (audio helper process), VAD,
  Parakeet, the muted wake, transcription mode. 4.4k lines.
- [speech](speech.md) `SpeechOutput`: Pocket TTS or Qwen3-TTS, the clip player, kept clips,
  text-mode stand-in. 1.7k.
- [signals](signals.md): the `[tag]: text` line format and the reading of a reply's sentences.
- [lexicon](lexicon.md) `Lexicon`: the owner's terms and corrections of mishearings.
- [reflex](reflex.md) `Reflex`: the first sound of a reply (EmbeddingGemma + two MLP heads), off as shipped. 0.4k.

The conversation:
- [turns](turns.md) `TurnController`: pause, draft, commit, barge-in, stop, notices. 1.5k.
- [brain](brain.md) `Brain`: System 1's session, the speak tool, context assembly, summaries,
  Jarvis's own tools. 3.7k.
- [reflector](reflector.md) `Reflector`: the memory pass. One background Sonnet query folds the
  turns into `MEMORY.md`, the threads, skills and intentions.
- [intentions](intentions.md) `Intentions`: timed things Jarvis holds to say later.
- [interpretation](interpretation.md) `InterpretationRuns`: experimental interpretations on how the owner and
  Jarvis work together, written at night or on request, off as shipped.
- [personality](personality.md) `Personality`: character essay, preset, prompt library, time sense.

State:
- [memory](memory.md) `MemoryStore`: SQLite (turns, summaries, notices, kv), the embedder thread.
- [notes](notes.md) `Notes`: `MEMORY.md`, the threads, the interpretations and the skills Jarvis keeps. 0.9k.
- [transcript](transcript.md) `ConversationReader`, `TranscriptLines`: the record as dated text.

Claude and the outside:
- [tools](tools.md) `Toolset`, `Access`: what a tool does (its act), how it is served, which paths
  are open.
- [sdk](sdk.md) `ClaudeGateway`: every Claude session, its options, hooks, rewind points.
- [agents](agents.md) `Agents`: Claude Code sessions Jarvis starts for long work.
- [sessions](sessions.md) `Sessions`: the owner's own Claude Code sessions.
- [mac](mac.md) `Mac` + [mac_mcp](mac_mcp.md): the Mac apps as tools (13k lines, 28% of src).
- [skills](skills.md) `Skills`: the bundled and owner plugins.

Shell and plumbing:
- [app](app.md) `JarvisApp`: builders, startup, shutdown, reload, init, logging. 2.4k.
- [ui](ui.md) `TerminalUI`: the Textual brain view and the line UI. 5.5k.
- [machine](machine.md) `Machine`: the drivers that differ by computer. [helpers](helpers.md): helper
  processes.
- [bus](bus.md) `EventBus`, [contracts](contracts.md), [config](config.md), `ids.py`, `cli.py`.

## How they talk

- **Hot path: direct awaited calls.** `turns` owns the sequence: `SpeechInput` events in,
  `Responder.listen/answer/stop` out, `SpeechOutput.say/stop` for sound. One owner sequences
  everything that reaches the speaker.
- **Bus for the rest.** `EventBus` carries perception (`SpeechStarted`, `PartialTranscript`),
  lifecycle (`SystemStatusChanged`), news (`Notice`, `NoticeTold`), UI input and
  bookkeeping (`TurnRecorded`, `ExchangeRecorded`). Events are frozen pydantic models in
  `contracts/events/`; the UI learns of everything through events only.
- **Ports** (`contracts/ports/`): `SpeechInputPort`, `SpeechOutputPort`, `ResponderPort`,
  `ListeningPort`, `ClipboardPort`, `PermissionsPort` let packages test against fakes.
- **Files and tables as interfaces between time scales.** System 1 reads `MEMORY.md`, the thread
  index and the intentions at session start; the reflector writes them in the background.

## Flows

- [flow-turn](flow-turn.md): a spoken sentence to Jarvis's voice and back into the record.
- [flow-memory](flow-memory.md): turns to `MEMORY.md`, threads and intentions; what System 1 sees.
- [flow-tool-call](flow-tool-call.md): a tool call from System 1 through the gates to the Mac.

## Where Jarvis is going

Self-improvement: the foundations are in place; next is the quality of what memory and threads accumulate, then a planning step Denis
judges, then a closed loop with a sandbox (text mode, `uv run jarvis --text`) that replays his
conversations against a new version.

## Developing

`uv run ruff format src tests tools`, `uv run ruff check src tests` and `uv run pytest -q` (two
workers, 30 s per test) are the gate.
`uv run jarvis --text --data-dir <scratch>` runs the real app on typed input. Conventions, test
fakes and the voice harness: [testing](testing.md).
