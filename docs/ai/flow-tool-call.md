# Flow: a tool call

1. **The call.** System 1 calls a tool: Claude Code's own (Read, Bash, WebSearch, ...), a `jarvis`
   tool (in-process MCP server `JarvisTools`: Mac sets, `mute`, intentions, sessions, agents,
   threads), loaded through `ToolSearch` unless always loaded (mute, chime, Safari; D-544).
2. **Commit gate.** `CommitGateHook` holds every call but `speak` and `ToolSearch` until the reply's
   turn commits (`Reply.cleared()`); a later piece or a cut denies it. A stopped reply's gate denies
   every later call.
3. **Boundaries.** `FolderPolicyHook` checks every file path against the one `ReadCheck` (Jarvis's
   root, the deny list, `data/` closed but `data/workspace`). The settings file from
   `WorkerPolicy` carries the same deny rules to the CLI.
4. **Permission.** Under `claude.permissions: auto`, the tools in a tool set's `JUDGED` (arbitrary
   action, send, delete, call, click) reach Claude Code's permission classifier; every other Jarvis
   tool is pre-approved. Under `safe`, sessions hold read-only tools.
5. **Sends.** Mail, WhatsApp and Safari sends return their full read-back; System 1 reads it to the
   owner; his yes runs the send (D-488, D-553).
6. **The act.** A Mac tool runs `OsaRunner` (JXA/AppleScript with `--` before argv), EventKit, or
   Quartz; `FocusKeeper` gives the front back; errors return as text (`tool_reply`).
7. **Record.** `ToolCalled`/`ToolAnswered` draw the tool block; `[Action]` lines enter the
   exchange; `ExchangeSummarizer` writes one Haiku summary per fixed exchange; tool names, outcomes
   and durations go to `debug.log`. Full tool output is never stored.
8. **A stop mid-call.** A call already executing finishes its step (at most `turns.step_wait_s`)
   and stays in the session with its result; a call still being written or held at the gate stops.

**Decisions.** D-478, D-488, D-504, D-523, D-526, D-544, D-546, D-563, D-569, D-570.
