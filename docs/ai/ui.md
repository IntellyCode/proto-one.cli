# ui: what the owner sees

**Owns.** `TerminalUI`: the Textual brain view (`JarvisTui`) with three views, `brain`,
`transcript`, `tasks` (`VIEWS`); the status bar (audio, mind, hands); the transcript (labelled
turns, Jarvis's reply growing clause by clause at speaking rate, collapsible tool blocks from
`ToolCalled`/`ToolAnswered`); the Tasks page (agent cards and the Recent inbox); the line UI on
prompt_toolkit; `tools/tui_harness.py` runs a scripted session headlessly and saves each frame
as SVG and text.

**One transcript.** `Transcript` (`transcript.py`, without Textual) holds the conversation as
objects in the order they began: an `Utterance` per turn of his (words shown, live words after
them), a `Reply` per reply of Jarvis's (its words as spoken so far, a block per tool call in
place), a `Slot` per line or lone block; `AgentStart` writes an agent's outcome into its start
block. An event finds its object by id, so a turn stands where it began: a line typed while he
speaks stands below his sentence. `entries` flattens the objects into frozen `Entry` values and
joins a voice turn to the same speaker's within 5 s. A record without words draws nothing, and a
reply whose voice failed keeps the words heard. `TranscriptView` draws the entries (`sync`: the
new tail, or the pane after a change above it); the line UI prints finished turns of the same
class. Both screens subscribe to `Transcript.EVENTS`, and a typed line reaches the screen through
the bus. A written reply arrives as `ClauseStarted` events like a spoken one.

**Platform.** `TerminalUI` imports `termios` where it reads or restores the terminal mode;
`JarvisTui` imports `TerminalDriver` (Textual's `LinuxDriver`) when it is built.

**Contract.** The UI learns of everything through bus events and `UiSources`; it calls no
component directly but the input it publishes (`UserTextSubmitted`, `StopRequested`).

**Decisions.** D-495 transcript is the main view; D-496; D-503 the owner draws as You; D-517,
D-518; D-534 tool rows appear as System 1 calls the tool; D-458 the submitted turn shows when
System 1 starts on it.

**Mistake.** 346 green tests on a runtime the owner never opens (another project, carried in the
orchestrator skill): run the artifact the owner uses.

**Evidence.** `r14_ui_bugs.md`.

**Tests.** `tests/ui/` (26 files); one `perf` test depends on machine load.
