# intentions: what Jarvis holds to say later

**Owns.** `IntentionStore` (the `intentions` table), `IntentionClock` (a due clock intention
becomes an `intention` speech proposal, closed once delivered; a missed one states its original
time, proposed as a `[Status]` line), `IntentionTools` (`hold_intention(text, at)`, `list_intentions`, `drop_intention`),
`Intentions.held` (one `<time> | <text>` line per open intention for the session prompt).

**Decisions.** D-125 intentions; D-128 a reminder closes when delivered; D-557 intentions are
timed only, content lives in threads. The reflector sees the held list as its `# Held for later`
section, one `<local time> | <text>` line per open clock intention, and writes an intention from
its reply as `intentions/<slug>.md` with a `due:` line; the reflector's module is
[reflector](reflector.md).

**Leak.** The table still carries the full Jarvis's kinds (`cue`, `night`, `curiosity`).

**Tests.** `tests/intentions/` (6 files).
