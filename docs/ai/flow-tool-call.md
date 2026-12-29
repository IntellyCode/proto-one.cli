# Flow: a tool call

1. **The call.** System 1 calls a tool: Claude Code's own (Read, Bash, WebSearch, ...), a `jarvis`
   tool (in-process MCP server `jarvis`, a `Toolset`: Mac sets, `mute`, intentions, sessions, agents,
   threads), loaded through `ToolSearch` unless always loaded (mute, chime, Safari; D-544).
2. **Commit gate.** `CommitGateHook` holds every call but `speak` and `ToolSearch` until the reply's
   turn commits (`Reply.cleared()`); a later piece or a cut denies it. A stopped reply's gate denies
   every later call.
3. **Boundaries.** `FolderPolicyHook` and the Mac tools ask the one `Access` (Jarvis's root, the
   deny list, `data/` closed but `data/workspace`). The settings file carries the same deny rules
   to the CLI.
4. **Permission.** The tool's act decides ([tools](tools.md)): under `auto`, `JUDGED` and `SEND`
   tools reach Claude Code's permission classifier and the others are pre-approved; under `safe`,
   sessions hold `LOOK` tools alone.
5. **Sends.** Mail, WhatsApp and Safari sends return their full read-back; System 1 reads it to the
   owner; his yes runs the send (D-488, D-553).
6. **The act.** A Mac tool runs `OsaRunner` (JXA/AppleScript with `--` before argv), EventKit, or
   Quartz; `FocusKeeper` gives the front back. `Toolset` bounds the call and answers an error as
   its sentence with `is_error`.
7. **Record.** `ToolCalled`/`ToolAnswered` draw the tool block; `[Action]` lines enter the
   exchange; `ExchangeSummarizer` writes one Haiku summary per fixed exchange; tool names, outcomes
   and durations go to `debug.log`. Full tool output is never stored.
8. **A stop mid-call.** A call already executing finishes its step (at most `turns.step_wait_s`)
   and stays in the session with its result; a call still being written or held at the gate stops.

**Decisions.** D-478, D-488, D-504, D-523, D-526, D-544, D-546, D-563, D-569, D-570, D-580.
