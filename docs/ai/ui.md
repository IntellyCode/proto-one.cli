# ui: what the owner sees

**Owns.** `TerminalUI`: the Textual brain view (`JarvisTui`) with three views, `brain`,
`transcript`, `tasks` (`VIEWS`); the status bar (audio, mind, hands); the transcript (labelled
turns, Jarvis's reply growing clause by clause at speaking rate, collapsible tool blocks from
`ToolCalled`/`ToolAnswered`); the Tasks page (agent cards and the Recent inbox); the line UI on
prompt_toolkit; `tools/tui_harness.py` renders screens to SVG without a device.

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
