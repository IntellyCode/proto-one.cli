# Plan: round 4 (bug fixes, then four features)

Decided with Denis on 2026-11-11. Bugs first (sections 1-3), then the features (4-7). Every
section is implemented by agents, checked by the orchestrator, and tested as stated.

Already done this session, awaiting Denis's live test: `config/prompts/voice.md` rewritten so the
first line speaks in passing and promises nothing the mind could contradict, every line reaches the
room as one clear conversation, and `<|nothing|>` is used only when the speech is meant for someone
else.

## 1. The voice keeps the mind's meaning (bug)

Now: `voice/voice.py` `_missing` (lines ~410-425) compares the voice's wording with the mind's
sentence for numbers, capitalised names and negations, and on a mismatch re-asks Haiku; a failed
retry speaks the first wording. Code steers generation, misreads words such as "I'll" as names and
drops real sentences, and let an inversion through ("I've noted it" spoken as
"I haven't noted it, so it's not saved").

Must: the voice words the mind's sentence keeping its facts, names, numbers and its yes or no
exactly; code never judges or re-asks for content.

Fix: delete `_missing`, the re-ask branch, their docstring lines and tests; the retry that remains
fires only when a query fails or returns an empty reply. Add to the answer section of `voice.md`
one rule, its negation entered in `tests/personality/test_prompt_phrasing.py`'s reviewed list:
"Your mind's sentence is the truth of what Jarvis says: keep its facts, names, numbers and its yes
or no exactly as written, and never reverse them."

Test: a quick API check (no harness): the logged cases through real Haiku with the real voice
prompt — the "I've noted it" sentence and a plot request as a first line — confirm
the meaning survives and the first line promises nothing.

## 2. The muted path hears whole sentences (bug)

Now (research/notes/wake_diagnosis.md): while muted, transcription starts at the VAD onset with no
audio before it; a pause of two sub-threshold VAD frames (64 ms, a comma) ends the segment and the
next start discards what came before; the tail under 0.5 s at a stop is never transcribed. "Hey
Jarvis, can you..." becomes "Hey Jarvis." and a new segment without the name, or the name is lost
("Java.", "Hey Job."). Denis's clips: name-first utterances wake 24/29, prefixed ones 12/22.

Must: while muted Jarvis transcribes whole sentences, first syllable to last, with comma pauses
inside one segment, so the comma rule sees "Hey Jarvis, can you...".

Fix (`audio/muted_name_search.py`, `audio/utterance_buffer.py`, config): `listen.preroll_s`
(default 1.0) of audio kept before each onset; the remaining tail transcribed at each stop; pauses
under a config value (default 1.0 s) kept as one segment. One log line per wake decision: at INFO
the decision (name found, punctuation around it, woke or not), at DEBUG also the words. Logging
levels otherwise unchanged.

Test: the diagnosis probe rerun on Denis's 51 clips and the synthetic set, wake rate before and
after (scratchpad/wake/rt.py).

## 3. Connection trouble within 5 seconds (bug)

Now (research/notes/network_silence.md): with Wi-Fi up and no internet the Claude CLI retried for
about 30 s per request and returned an ordinary result marked `is_error`, which Jarvis treated as
an empty reply; the connection-trouble line fires only on a raised connection error. Jarvis sets no
request timeout.

Must: when Claude is unreachable Jarvis says its connection-trouble line within about 5 s.

Fix: in `sdk/sdk_session.py` an error result raises `ConnectionTroubleError`, so the voice, the
mind and the drafter take their existing trouble path. A config value (for example
`claude.request_timeout_s: 5`) is passed to every session as the CLI's timeout and retry
environment variables; the exact variable names are read from the bundled CLI before use.

Test: a fake session returning an error result produces the trouble line; the config key; one real
run against an unreachable endpoint confirming the CLI gives up after about 5 s.

## 4. Several voices in one segment (feature)

Now: one segment gets one voiceprint and one label; speakers taking turns inside one segment show
as one person.

Must: a segment with speakers taking turns splits at each change of voice; each run is its own
labelled line in the transcript and its own speech line for the mind and the voice.

Fix (research/notes/speaker_split.md): a `SegmentSplitter` class in `people/`, called by the
speaker labeller at segment end for segments of 3 s or more: CAM++ windows of 1.0 s every 0.5 s,
windows grouped by cosine similarity (0.3) and smoothed over 3 windows; each run goes through
`TrackAssigner` and is published as its own `SpeakerLabelled` with start and end times;
`SpeakerRuns` already splits words by label span. Values in config. Cost about 1.35 s per 15 s
segment on a worker thread. Turns of 3 s or more split reliably, 1.5-2 s partly, 1 s or less merge
into the neighbour; overlapping speech stays out of scope.

Test: the synthetic set (change points found, words in the right run, no splits in single-speaker
clips) and one recording of two people taking turns.

## 5. Typed in, typed out (feature)

Now: a typed line is treated as the owner's speech, can unlock private memories, and its answer is
spoken aloud.

Must:
- A typed line reaches the mind, the voice and the code as `[Typed]: ...`, an input marker all
  three see. Identity is unverified: "It's Denis" is taken at its word for the conversation;
  private memories stay locked for typed lines (a code safety net in the privacy filter).
- Replies carry no marker: the paradigm states replies are plain words, so no model says "Typed".
- A typed-mode flag: once a typed line arrives, everything Jarvis says (first lines, asides,
  answers, task results) is shown as text in the live area where speech appears, without audio,
  until someone speaks to Jarvis; speech then continues until someone types again. The pipeline is
  identical; only text-to-speech is skipped. The voice still words everything.
- Startup is in speech mode. Typing works while the microphone is muted.
- The header's state word reads "typing" where it would read "speaking".

Fix: an agent traces the touchpoints first (the paradigm tag, the typed turn path in
`turns/commit_sequence.py`, the speaker runs, the privacy filter in `memory/retriever.py`, the
speech output route, the UI state word).

Test: a typed turn is answered as text with no playback; a spoken turn after it is spoken; private
memories stay out of a typed turn's context.

## 6. Hot reload with Ctrl+R (feature)

Now: loading new code means quitting, which ends the conversation, runs the end-of-conversation
passes and starts a fresh conversation; guests and tasks are lost.

Must: Ctrl+R reloads Jarvis with the new code and the same conversation continues; every other
start stays as today.

Fix (research/notes/hot_reload.md), a fresh process in the same terminal:
1. Ctrl+R waits for the current reply to finish and immediately checks the new code imports
   (about 1-2 s). If the import fails, the current Jarvis keeps running and the error message
   appears as a system line in the transcript.
2. The live state is saved to `data/run/reload.json`: conversation id and timestamps, the mind's
   and voice's carried lines and summary, mute state, temporary guests with their voiceprints, the
   requests of running tasks.
3. Shutdown skips ending the conversation; the terminal is restored; `uv sync` runs when
   `pyproject.toml` changed; the same command line starts again (`os.execve`).
4. The new process reads the reload file: the conversation resumes (the orphan close skips it), the
   mind and voice open with their carried history, guests and mute are restored, and tasks are
   re-queued at once from their original request. If the new process fails to start, it ends.

Estimate 6-8 s per reload (from logged startup times, unmeasured). The mind's "reload yourself"
tool and a supervisor process stay out of scope.

Test: save and restore of each piece of state; no `ConversationEnded` on reload; a broken import
keeps the old Jarvis running; one live harness check (talk, Ctrl+R, the conversation id, the
mind's memory of the last turns and a guest survive).

## 7. Worker names (feature)

Now: a running task appears under its internal id (`K-01M7...`) in the brain view, the
transcript's task lines and the mind's and voice's context.

Must: every place that shows `K-...` today shows "Core 1", "Core 2", ... instead. A task takes the
lowest free number when it starts and frees it when it ends. The mind and voice speak of a task's
work as their own, in the first person ("I'm still working on the plot"): a core is Jarvis
thinking on another thread. The internal ids stay in logs and the database.

Fix: one numbering class assigns and frees the numbers; the brain view, the transcript task
lines and the task context lines of the mind and voice show the core name; the paradigm and the
mind's and voice's prompts state that a core's work is their own.

Test: numbers assigned lowest-free and reused after a task ends; no `K-` id in the rendered UI or
the prompts' task lines; a quick API check that the voice speaks of a core's result in the first
person.
