# bus: in-process events

**Owns.** `EventBus`: `publish` on the loop, `publish_threadsafe` and `call_soon` from threads,
`subscribe(*types)` returning a bounded `Subscription` (default 256). At the bound a lossy event
(`VadFrame`, `PartialTranscript`) drops its oldest; control events are held (D-204). Matching is
by `isinstance`. Every event: a frozen pydantic model in `contracts/events/`, one per file. DEBUG
logs one `Event: type=…` line per event.

**Tests.** `tests/bus/` (3 files).
