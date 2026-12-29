# sessions: the owner's Claude Code sessions

**Owns.** `Sessions`: `SessionRegistry` (live sessions of the owner's terminal and editor
clients, Agent SDK entrypoints left out), `SessionTranscript`, `SessionMessenger` (writes
`Message from Jarvis, for <owner>:` to a session's socket), `SessionWatcher` (`watch(session,
until)` fires once on the next reply or the busy-to-idle flip and publishes a
`[Session <name>]` notice that lapses after 30 minutes),
`SessionIndex` (stored sessions, newest first), `SessionTools` (`list_sessions`,
`sessions_recent`, `read_session`, `watch_session`, `message_session`, `interrupt_session`).

**Rule.** Data another program owns (Claude Code's registry and transcripts) is read statelessly
each time; offsets and caches only on data Jarvis owns. `SessionMessenger` reads the receiver's
status at once, then every 0.25 s until `START_WAIT_S` (3 s).

**Watching.** `SessionWatcher` looks at each watched session's registry entry and transcript every
0.5 s and reads the registry at every change and every `RESYNC_S`, so a finished session
is told within a second. A watch added or replaced during a poll is read at the next one.

**Decisions.** D-451, D-453 entrypoint `sdk-py-jarvis`, D-459, D-527 messages go at once, D-541
one tool sends, one tool watches.

**Tests.** `tests/sessions/` (9 files). Evidence: `r11_sessions.md`.
