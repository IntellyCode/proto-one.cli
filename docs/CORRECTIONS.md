# Correction plan

Defects found by review after the voice split, with what each item requires. Each item keeps
`uv run ruff check src tests` clean and `uv run pytest -q` green, gives every behaviour change a
test, and names the old and new assertion when a test changes.

1. **The immediate first sound.** The bridge or social line is fetched by `_floor`, but speech
   started only inside `_answer`, after the transcript flush and the user-turn write. The line
   plays the moment it exists, through one speech stream, concurrent with the flush and the
   write. A test with a slow flush of at least 0.8 s shows the line reaching speech within
   0.15 s of commit.
2. **Haiku voicing never drops a sentence.** Retries with backoff (`voice.retries`, default 2, a
   doubled `voice.retry_backoff_s`), a fidelity check against the mind's numbers in digit and
   spelled form, capitalised names, citations and negations with one corrective retry, then
   speak-anyway with both texts logged. An exhausted sentence is recorded as unspoken. When every
   attempt is a connection failure, one configured connection line is spoken, the answer ends,
   and the status shows the trouble.
3. **Network and API failures never break the conversation.** Every live path catches connection,
   timeout and API errors, logs at WARNING with the role, and retries where it helps; when a turn
   cannot continue, the connection line is spoken, the state returns to idle and the turns are
   recorded. Background passes skip the tick and retry on schedule. Nothing reaches the app loop.
4. **The long-lived voice session.** A measured cost per session sets the cap at ten times it; a
   budget error hands over and retries the sentence; handover retries are bounded with a backoff;
   a reconnect is seeded with the carried lines; the session is taken inside the lock.
5. **`BridgeGenerator.cancel` on a lazy session.** Cancel and query guard a session that is still
   opening; cancelling during an open never raises; the serial-numbered-query fix stays.
6. **Listening and mute state.** Every opening clears an armed mute; an idle close waits while an
   utterance is in progress; every mute and unmute logs its reason; only the name and the owner
   open the gate.
7. **Clause-splitting coverage.** Every assertion from the deleted splitter is ported to the code
   that now owns it or recorded as retired with a reason.
8. **Records, naming and docs.** One decision for the voice owning every spoken sentence, one for
   the usage gate, the narrator configuration folded into the voice, the aside validator moved
   into the voice package, and the helpers inside `voice.py` split into prompt rendering and text
   cleaning.
9. **Name gate measurement.** False accepts and rejects measured over ordinary sentences and name
   variants, recorded in `research/notes/`, with the threshold chosen from that measurement. The
   name match runs on the dictionary.
