# intentions: what Jarvis holds to say later

**Owns.** `IntentionStore` (the `intentions` table), `IntentionClock` (a due clock intention
is published as a `Notice` under its id, a `[Status]` line, and closed once told; a late one states
its time), `IntentionTools` (`hold_intention(text, at)`, `list_intentions`, `drop_intention`).
`Intentions.hold(text, due_ts, slug=None)` stores an intention for the tool and the reflector; a
slug (a thread's) holds one open intention, so a new one closes the previous as dropped
(`kv` key `memory_pass.intention.<slug>`). `Intentions.held(time_format)` gives one
`<time> | <text>` line per open timed intention, in the configured zone: the session prompt's form,
and the reflector's `# Held for later` with `notes.DUE_FORMAT`. A row is `intention_id`, `text`,
`due_ts` (NULL for one without a time, which never fires), `status`, `created_ts`, `done_ts`.

**Decisions.** D-125 intentions; D-128 a reminder closes when delivered; D-557 intentions are
timed only, content lives in threads. The reflector writes an intention from its reply as
`intentions/<slug>.md` with a `due:` line ([reflector](reflector.md), [notes](notes.md)).

**Tests.** `tests/intentions/` (6 files).
