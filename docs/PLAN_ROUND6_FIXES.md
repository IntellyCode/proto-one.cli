# Round 6 fixes: orchestration plan

This document is the complete brief for fixing what the round 6 verification and the trace of a
thought's life found. An orchestrator that has never seen this project follows it from top to
bottom. Read all of it before doing anything.

---

## 0. Your role

You are the **orchestrator**. You brief sub-agents, check what they return, run the suite and the
verifiers, and report to Denis. You write code yourself only for a change confined to one file, and
you say so first ("This is a single-file change; I make it directly").

The work runs in **five waves** (section 5). Agents inside one wave run **in parallel** on disjoint
files; a wave starts only after the previous wave's check (section 5.6) passed. After wave 4 you
**stop** and report to Denis (section 7). Wave 5 runs only after Denis writes that it may.

You never run `git commit`, `git push`, `git stash`, `git reset`, `git checkout` or `git switch`.
Denis commits.

## 0a. Vision, way of thinking, mistakes to check against

`docs/PLAN_ROUND6_FINISH.md` holds them; they apply here word for word:

- section **0a**: the vision (one mind, two speeds; System 1 speaks, System 2 passes thoughts);
- section **0b**: how to think (models decide, code connects; no caps on models; trust nothing
  unchecked; small finished steps);
- section **0c**: the table of 27 mistakes from earlier rounds. Check every brief before sending it
  and every diff before accepting it against that table.

## 1. Read before anything else

1. `CLAUDE.md`, `.claude/memory/MEMORY.md` and `.claude/memory/project-jarvis-round6.md`.
2. `docs/PLAN_ROUND6_FINISH.md` sections 0a-0c, 1, 2, 4b and 5 (rules, pitfalls, diff check,
   brief template).
3. `docs/PLAN_ROUND6.md` sections 3 and 4 (the design and the contracts).
4. This document.

Section 2 of `docs/PLAN_ROUND6_FINISH.md` ("Denis's rules and preferences") applies in full to
every agent. Every brief quotes its subsections 2.1-2.6 by reference and repeats these lines
verbatim:

> File edits go through the Read, Edit and Write tools only: no `sed`, `awk`, `perl`, shell
> redirection, heredocs or Python one-liners that write files. No commits, no branch changes,
> never start the app, never read `.env`, never edit `config/local.yaml`, never touch `data/`.

## 2. Where the work stands

All of round 6 sits uncommitted on `main`. In a scratch copy on 2026-11-12, `uv run pytest -q`
reported `4 failed, 2093 passed` before `research/notes/` was copied in and `3 failed` after: the
three round-trip tests of `tests/signals/test_signal_parser.py` (F3). The run also printed the
`JarvisTui.on_unmount` `AttributeError` (F26) as an unraisable warning.

Before wave 1, run and keep the output for your first report:

```
git status --short
uv run ruff check src tests tools
uv run pytest -q 2>&1 | tail -5
```

## 3. How a thought lives today (the trace this plan rests on)

1. System 1's generation ends; `Exchange` publishes `ExchangeRecorded(conversation_id, turn_id,
   lines)` (`brain/exchange.py:36-49`).
2. `ReflectionLoop` appends the lines to `RoomLog`, starts a pass or sets the dirty flag
   (`reflection/reflection_loop.py:102-106,136-150`). The pass sends the `[Tasks]` tally, the
   gathered notes and `RoomLog.pending()`, and advances the cursor on success (`:152-183`).
3. `pass_thought` stores the thought and queues it in `ThoughtQueue`; a `second` thought publishes
   `ThoughtPassed` (`reflection/reflection_tools.py:181-203`, `reflection/thought_queue.py:34-40`).
4. `TurnController` routes a second thought: it waits while the owner speaks or pauses; at any other time
   `take_second` removes it and `ReplyRunner.steer` steers the generating reply, or `Interjection`
   runs it (`turns/turn_controller.py:352-385`).
5. `Responder.steer` queues the injection and interrupts the session; `_stream` sends it as the
   next query (`brain/responder.py:422-439,546-577`). `SpokenReply` drops the waiting sentences,
   stops at the playing clause's end and speaks the steered answer as the next utterance
   (`turns/spoken_reply.py:96-115`).
6. A queued thought rides with the owner's next turn: `ContextAssembler.for_turn` takes every
   queued thought, renders `[Second thought]` and `[Background thought]` lines and publishes
   `ThoughtResolved(absorbed)` through `ThoughtQueue.take` (`brain/context_assembler.py:198-202`,
   `reflection/thought_queue.py:42-50`).
7. `ThoughtResolved` reaches `ReflectionLoop`, which writes the fate through `ThoughtQueue.resolve`
   and adds a `[Reflection]` fate line to the next pass (`reflection/reflection_loop.py:110-117`).
8. The lessons capture lists the thoughts with fate and voicing turn (`lessons/capture_pass.py:
   90-120`); `Calibration` builds System 2's bar line and worked cases from fates, outcomes and
   `voiced_turn_id` (`reflection/calibration.py:42-110`).

## 4. The fixes

Every fix states: what happens today and where; the consequence for Denis; the files; the exact
behaviour after the fix; the test that proves it; and the docstring wording where a public method
or class changes. "Reproduced" means a probe in the scratchpad showed it; "reasoned" means the
code path was read line by line. Fixes F1-F17 come from the trace; F18-F29 from the verifiers and
the open list.

### F1. The steer's drain reads the steered answer (MUST, reproduced)

**Today.** `Responder.steer` awaits `SdkSession.interrupt()` (`brain/responder.py:438`), whose
drain loop reads messages while `_in_flight` holds (`sdk/sdk_session.py:190-197`). In the app,
`SpokenReply._run` pumps the reply in its own task (`turns/spoken_reply.py:137-143`), so that task
reads the aborted `ResultMessage`, `_stream` sends the steer as the next query at once
(`brain/responder.py:566-571`), `_in_flight` turns true again, and the drain loop goes on reading
the **steer query's** messages to its end. A probe with the real `Responder`, the real
`SdkSession` and a scripted client (scratchpad `trace6/repo/tests/brain/test_probe_steer_race.py`)
traced it:

```
TRACE Task-5 StreamEvent The paper is from 2021.  in_flight True
TRACE Task-5 StreamEvent late0  in_flight True
TRACE Task-3 ResultMessage error_during_execution in_flight False
TRACE Task-5 NoneType None in_flight False
TRACE Task-3 StreamEvent Actually, it is from 2019.  in_flight True   <- the drain reads the repair
TRACE Task-5 ResultMessage success in_flight False
```

**Consequence.** Every second thought that steers a running reply goes silent: Denis hears the
answer stop at a clause boundary and then nothing; the store records `declined`, and System 2's
calibration counts it as a wrong thought. The unit test
`tests/brain/test_responder.py::test_steer_interrupts_the_running_reply...` passes because it
parks the consumer and uses a fake session.

**Files.** `src/jarvis/sdk/sdk_session.py`, `tests/sdk/test_sdk_session.py`.

**After.** Each `ask()` takes a query number. `interrupt()` notes the number of the query in flight
when it is called and drains only that query; a message of a later query stays for its own reader.
`_receive` takes the query number and returns None once that query is out of flight or a later
query started. Class docstring sentence to add: "`interrupt()` drains the query in flight when it
is called, up to that query's `ResultMessage`; a query started afterwards keeps all of its
messages."

**Test.** `tests/sdk/test_sdk_session.py::test_an_interrupt_drains_only_the_query_in_flight`: a
`StubClient` whose `interrupt()` queues a late delta and an aborted result after 10 ms and whose
`query()` queues its script after 10 ms; a task pumps `ask("one")` and, after its end, at once
iterates `ask("two")`; the test awaits `interrupt()` after the first delta; it asserts the pump
collected every message of `two` (its delta and its `RunResult`). Copy the scripted client from
the probe file into the test module.

### F2. The `repair` turn violates the turns CHECK (MUST, reasoned; verifier A)

**Today.** `literals.py:50`, `commit_sequence.py:216` and `interjection.py:62` write
`end_of_turn_mode="repair"`; the CHECK in `memory/schema.sql:17-18` lacks it. The write raises
`IntegrityError`; `CommitSequence.voice` logs it and the assistant turn is lost
(`commit_sequence.py:112-113`); in `Interjection._run` the raise also skips the thought's fate
(`interjection.py:98-99`).

**Consequence.** Every repair Jarvis speaks vanishes from the transcript, the memory ingest and the
lessons capture.

**Files.** `src/jarvis/memory/schema.sql`, `src/jarvis/memory/migrator.py`,
`tests/memory/test_migrator.py`, `tests/memory/test_database.py`, `docs/ARCHITECTURE.md` (section
4.2 only).

**After.** Schema version 7. `schema.sql` lists `'repair'` in the `end_of_turn_mode` CHECK and
`('clip_bank','none')` in the `bridge_source` CHECK. `migrator.py`: `SCHEMA_VERSION = 7`; a
constant `TURNS_TABLE_V7` holds the full `CREATE TABLE turns_v7 (...)` with every current column
in the order of `schema.sql`; the step `if version < 7:` runs `_rebuild_turns(connection)`, which
creates `turns_v7`, copies every row with its `rowid` (`INSERT INTO turns_v7 (rowid, <columns>)
SELECT rowid, <columns with bridge_source mapped: CASE WHEN bridge_source = 'haiku_speculative'
THEN 'none' ELSE bridge_source END> FROM turns`), compares the counts (`MigrationError` on a
mismatch), drops `turns`, renames `turns_v7` to `turns`, recreates `turns_conv_ts`, runs
`PRAGMA foreign_key_check` and the `turn_fts` integrity check (`INSERT INTO turn_fts (turn_fts,
rank) VALUES ('integrity-check', 1)`, as `_rebuild` does for `memory_fts`). The `rowid` copy keeps
`turn_fts` (external content on `rowid`) and `turn_vec` aligned. The `Migrator` docstring gains:
"a version-1 to version-6 database rebuilds `turns` with the version-7 CHECKs, every row and rowid
kept, and `user_version` becomes 7. A fresh database starts at version 7."

`docs/ARCHITECTURE.md` 4.2: the heading reads `version 7`; a new paragraph after the round 6
sentence: "Round 6 rebuilds `turns` at version 7: `turns.end_of_turn_mode` adds `'repair'` and
`turns.bridge_source` drops `'haiku_speculative'`." `tests/memory/test_database.py`: rename the
test to `test_schema_equals_architecture_section_4_2_at_version_7`; parse the two phrases
"`turns.end_of_turn_mode` adds `'...'`" and "`turns.bridge_source` drops `'...'`" from the section
and apply them to the round-1 `turns` statement, as the test does for `memories.kind`.

**Tests.** `tests/memory/test_migrator.py::test_a_version_6_database_rebuilds_turns_with_repair_and_keeps_its_rows`:
build a version-6 database (the fresh schema of version 6: take `schema.sql`, put the old turns
CHECKs back, set `user_version = 6`), insert three turns (one `haiku_speculative`, one with FTS
text), migrate, assert `user_version == 7`, three rows, the old bridge row reads `none`, an insert
with `end_of_turn_mode='repair'` succeeds, a full-text search finds the FTS turn, and a snapshot
file exists. Update the existing "fresh database at version 6" and "migrated schema equals fresh"
tests to version 7. `uv run pytest -q tests/memory` passes.

### F3. `[Second thought]` lines fail to parse back (MUST, reproduced by the suite; verifier A)

**Today.** `SignalRenderer` writes `[Second thought]` and `[Background thought]` through `HEADS`
(`signals/signal_renderer.py:3`); `SignalParser` matches only the tag literals
(`signals/signal_parser.py:6-11`). Three tests fail.

**Consequence.** Stored history with thought lines reads back with those lines glued to the line
before them.

**Files.** `src/jarvis/signals/signal_parser.py`, `src/jarvis/signals/signal_renderer.py` (export
of `HEADS` only if needed), `tests/signals/test_signal_parser.py`.

**After.** The parser matches each rendered head: a tag whose `HEADS` entry exists matches its head
and yields the tag (`"Second thought"` yields `SecondThought`). Docstring sentence stays: "Text
that `SignalRenderer` wrote parses back to the records it rendered."

**Test.** The three failing tests pass unchanged.

### F4. One renderer of thought lines (SHOULD, reasoned)

**Today.** `brain/thought_lines.py:7-10` renders `text (from grounds).`; `turn_controller.py:
363-376` renders its own `text (grounds)`; `second_thought_line` (`thought_lines.py:13-15`) has
no caller.

**Consequence.** System 1 reads the same kind of thought in two forms.

**Files.** New `src/jarvis/signals/thought_lines.py` (moved from `brain/`, module of functions as
today), delete `src/jarvis/brain/thought_lines.py`, the import line in
`src/jarvis/brain/context_assembler.py`, new `tests/signals/test_thought_lines.py`.

**After.** `second_thought(thought)` and `background_thought(thoughts)` live in
`jarvis/signals/thought_lines.py`; `second_thought_line` is deleted. `TurnController` builds its
injection line with `second_thought` (wave 2, F9).

**Test.** `tests/signals/test_thought_lines.py`: a second thought renders as
`[Second thought]: <text> (from <grounds>).` through `SignalRenderer`; two background thoughts
join oldest first into one `[Background thought]` line.

### F5. Thoughts link to the turns that carried or voiced them (MUST, reasoned; verifier A)

**Today.** `context_assembler.py:218-223` builds `injected_ids` without thought ids; a steered
thought's id never joins `last_injected_ids`; `ThoughtResolved` carries no turn
(`contracts/events/thought_resolved.py`); `ThoughtQueue.resolve` calls `set_fate` without
`voiced_turn_id` (`thought_queue.py:67`). The steered fate is published from the repair future
(`turn_controller.py:387-397`) before `CommitSequence._record` writes the turn.

**Consequence.** The lessons capture never sees "thoughts in context" or "voiced in turn"
(`capture_pass.py:102-104,117-118`); `Calibration._case` finds no spoken turn and returns None for
every case (`calibration.py:94-103`), so System 2's prompt never carries a worked case.

**Files.** Contracts (wave 1): `contracts/events/thought_resolved.py`. Brain (wave 2):
`brain/turn_context.py`, `brain/context_assembler.py`, `brain/responder.py`. Turns (wave 2):
`turns/turn_recorder.py`, `turns/commit_sequence.py`, `turns/interjection.py`,
`turns/spoken_reply.py`, `turns/reply_runner.py`, `turns/turn_controller.py`. Reflection (wave 2):
`reflection/thought_queue.py`, `reflection/reflection_loop.py`.

**After.**
- `ThoughtResolved` gains `turn_id: str | None = None`, docstring: "The fate a passed thought
  reached; `turn_id` is the assistant turn that voiced it, set for `voiced`."
- `TurnContext` gains `thoughts: list[Thought] = []`; `for_turn` puts the taken thoughts there and
  appends their ids to `injected_ids` after the memory, gist and trait ids.
- `Responder` adds each steer's `source_ref` (kind `second_thought`) to `_injected` when the steer
  query is sent, and an `inject()` of kind `second_thought` sets `_injected` to the prompt ids,
  then `injection.source_ref`, then the thought ids of its context (F16).
- `TurnRecorder.reply` returns the written `TurnRecord`, or None when it wrote nothing.
- `SpokenReply.steer(steering, thought_id)` records the thought on the segment the steer opens;
  after `speak()`, `steered` maps each thought id to `"spoke"` (its segment spoke words),
  `"silent"` (its segment ended unstopped with no words: System 1 replied `<|nothing|>`) or
  `"cut"` (the reply was stopped or closed before its segment spoke). `ReplyRunner.steer(injection)`
  passes `injection.source_ref` and returns whether the responder took it (bool).
- `CommitSequence` takes `resolved: Callable[[str, ThoughtFate | None, str | None], None]`. After
  `recorder.reply` returns (and in the `finally` of `voice()` and `text()` when recording raised),
  it calls `resolved(id, "voiced", turn.turn_id)` for `spoke`, `resolved(id, "declined", None)` for
  `silent` and `resolved(id, None, None)` for `cut`. `Interjection._run` does the same for its
  reply's `steered` and for its own `thought_id` (spoke: voiced; said nothing while still current:
  declined; said nothing after the runner cut it: None), also when `recorder.reply` raises; it
  writes `end_of_turn_mode="repair"` when its reply repaired.
- `TurnController._resolve(thought_id, fate, turn_id)`: fate None puts the thought back through
  `ThoughtPort.put_back([thought])` (F7); any other fate publishes
  `ThoughtResolved(thought_id, fate, turn_id)`. The controller keeps the `Thought` of each delivered
  id in a dict until it resolves. `_await_fate` and the watchers are deleted.
- `ThoughtQueue.resolve(thought_id, fate, turn_id)` writes `set_fate(thought_id, fate, ts,
  turn_id)`; `ReflectionLoop` passes `event.turn_id`.

**Tests.**
- `tests/brain/test_context_assembler.py`: a queued second and a queued background thought appear
  at the end of `injected_ids` and in `TurnContext.thoughts`.
- `tests/brain/test_responder.py`: after a steer, `last_injected_ids` ends with the thought id.
- `tests/turns/test_commit_sequence.py`: a spoken steer calls `resolved("R-1", "voiced", <id of the
  written assistant turn>)` after the turn is in the log; a `<|nothing|>` steer calls
  `("R-1", "declined", None)`.
- `tests/turns/test_interjection.py`: a repair whose turn write raises still calls `resolved`.
- `tests/reflection/test_reflection_loop.py`: `ThoughtResolved(voiced, turn_id="T-9")` stores
  `voiced_turn_id == "T-9"`.
- `tests/reflection/test_calibration.py`: a voiced thought with an outcome and a stored turn yields
  one worked case quoting the turn's text.

### F6. Thoughts taken by a withdrawn early reply go back to the queue (MUST, reasoned; verifier A)

**Today.** The early reply calls `for_turn` (`responder.py:461-467`), which takes and resolves
every queued thought as `absorbed` (`context_assembler.py:198`, `thought_queue.py:42-50`);
`withdraw()` keeps no copy (`responder.py:316-330`). A re-anticipation on a changed partial
withdraws and re-takes, so the second early reply finds the queue empty.

**Consequence.** A second thought that waited for Denis's turn disappears when he goes on speaking
after a pause; the store says `absorbed`.

**Files.** Contracts (wave 1): `contracts/ports/thought_port.py`. Reflection (wave 2):
`reflection/thought_queue.py`. Brain (wave 2): `brain/early_reply.py`, `brain/responder.py`,
`brain/brain.py`.

**After.**
- `ThoughtPort.take` removes and returns the thoughts and publishes nothing. New
  `ThoughtPort.put_back(thoughts)`: "Returns `thoughts` to the front of the queue, oldest first; a
  `second` thought among them is published again as `ThoughtPassed`."
- `Responder` receives the `ThoughtPort` (Brain passes the same port it gives `ContextAssembler`).
  A query's thoughts become `absorbed` (`ThoughtResolved` published by the responder) once the
  query yielded its first sentence or ended without error; a query that raises before either puts
  them back. `EarlyReply.thoughts` holds the thoughts of the early query; adoption in `mind()`
  publishes `absorbed` for them; `withdraw()` puts them back.
- `ThoughtQueue` docstring: "`take` hands System 1 every queued thought of a conversation, oldest
  first; `put_back` returns thoughts to the front of the queue."

**Tests.** `tests/brain/test_responder.py::test_a_withdrawn_early_reply_puts_its_thoughts_back`:
queue a second thought in a fake port, anticipate, wait for the early query, withdraw; the port
holds the thought again and no `ThoughtResolved` was published. A second test: adoption publishes
`absorbed` once. `tests/reflection/test_thought_queue.py`: `take` publishes nothing; `put_back`
restores order and republishes `ThoughtPassed` for a second thought.

### F7. A barge-in into a steered or interjected repair loses the fate (MUST, reproduced)

**Today.** After a steer, a cut (`ReplyRunner.cut`, the barge-in path) before the repair plays
leaves the repair future pending; `SpokenReply.close()` cancels it (`spoken_reply.py:125-126`) and
`_await_fate` returns silently (`turn_controller.py:387-392`). Probe
(`trace6/repo/tests/turns/test_probe_steer_turn.py`): `repair future = cancelled`. When the steer
query already ran, the stopped segment reports no words and the fate reads `declined`. In
`Interjection.repair`, a barge-in before the first word also resolves `declined`
(`interjection.py:98-99`).

**Consequence.** The row stays `queued` forever, or reads `declined` although System 1 never
weighed the thought; Denis's reaction is lost to System 2's learning.

**Files.** The turns files of F5.

**After.** F5's `"cut"` outcome and `resolved(id, None, None)` put the thought back; Denis is
speaking after a barge-in, so the thought rides with his turn and becomes `absorbed` there.

**Test.** `tests/turns/test_commit_sequence.py::test_a_barge_in_before_the_repair_plays_puts_the_thought_back`
(the probe's scenario): `resolved` receives `("R-1", None, None)`.
`tests/turns/test_interjection.py`: a repair cut before its first word calls `resolved("R-1",
None, None)`. `tests/turns/test_turn_controller.py`: fate None calls `put_back` on `FakeThoughts`.

### F8. Two steers stacked before the first cut mislabel the first (SHOULD, reasoned; verifier A)

**Today.** Each `SpokenReply.steer` queues its own `CUT` and future (`spoken_reply.py:108-115`);
the responder merges both into one query (`responder.py:568-571`); the second `CUT` ends an empty
segment, so the first thought reads `declined` (`spoken_reply.py:88-92`).

**After.** A steer that arrives while a `CUT` waits unread joins that segment: both thoughts share
the segment's outcome.

**Test.** `tests/turns/test_spoken_reply.py::test_two_steers_before_the_cut_share_one_segment`:
both ids map to `"spoke"`.

### F9. A second thought in the gap before generation starts stops Denis's answer (MUST, reasoned)

**Today.** `Responder.generating` is true only inside `_stream` (`responder.py:560`). Between the
commit and the first query (final transcript, context assembly) the controller sees
`answer_speaking` with nothing generating; `ReplyRunner.steer` returns None and
`_deliver_thought` starts `Interjection.repair` with `runner.start` (`turn_controller.py:378-381`),
which replaces the commit reply as current. `CommitSequence._mind` then finds itself
non-current and yields nothing (`commit_sequence.py:173-175`). `_route_seconds` also runs only on
`ThoughtPassed` and on idle ticks (`turn_controller.py:327-330`), so a thought that waited through
Denis's turn and missed its context reaches him only after the answer. `_deliver_thought` awaits
the steer's drain while holding the controller lock (`turn_controller.py:200-201,378`), which
holds back barge-in handling for the drain's length.

**Consequence.** Denis asks a question and Jarvis answers with an unrelated "actually..." while his
question gets no answer.

**Files.** `turns/turn_controller.py`, `turns/reply_runner.py`, `turns/spoken_reply.py`.

**After.**
- `SpokenReply.streaming`: true while its pump runs. `ReplyRunner.streaming`: true while the
  current reply's stream is open.
- `_route_seconds` per waiting id: owner speaking or paused, wait; responder generating, take and
  steer; current reply streaming, wait; idle, or the stream ended with audio playing,
  take and run `Interjection.repair`. `_tick` calls `_route_seconds` in every state. Undelivered ids
  stay in `_seconds`.
- The steer runs in a task outside the controller lock; when the responder took nothing, the task
  puts the thought back (`put_back`), which republishes `ThoughtPassed` for a fresh routing.
- The injection line comes from `jarvis.signals.thought_lines.second_thought` (F4).
- `TurnController` docstring sentences for thoughts, replacing lines 72-78: "A `second` thought of
  `ThoughtPassed` waits while the owner speaks or pauses and while the current reply's stream is
  open with nothing generating; it steers the reply while the responder generates, and the
  interjection runs it when nothing streams. Each tick routes the waiting thoughts again. The reply
  that carried a thought reports its fate, and the controller publishes it as `ThoughtResolved` or
  puts the thought back."

**Tests.** `tests/turns/test_turn_controller.py`: with `FakeResponder.delay_s = 1.0`, a
`ThoughtPassed` right after the commit starts no interjection, the user turn is answered, and the
thought steers the reply once it generates; a thought queued during `user_paused` whose turn
context missed it steers the answer on the first tick in `answer_speaking`; a barge-in event
handled during a steer's drain is processed before the drain ends (fake steer that waits on an
event).

### F10. A pass runs with an empty conversation id (MUST, reasoned; verifier A as SHOULD)

**Today.** `ReflectionLoop._conversation_id` starts empty, returns to empty at `ConversationEnded`
(`reflection_loop.py:64-65,127`), and is absent from the reload snapshot (`reflector.py:82-93`).
`Responder.inject` binds its exchange to `self._origin[0] or ""` (`responder.py:400`), and
`_origin` is `(None, None)` after a rotation and after a reload. A System 2 task that ends between
conversations, or any injection before the first spoken turn of a conversation (a task result, a
heartbeat), starts a pass with conversation `""`. `ThoughtStore.add` then raises `IntegrityError`
(`thoughts.conversation_id REFERENCES conversations`, its docstring at
`thought_repository.py:48-50`), and the tool call fails. After a reload, the early reply builds its
context for conversation `""` (`responder.py:311,461-467`): the restored queued thoughts stay
untaken and the turn's `[Said aloud]` and task lines go missing. `ExchangeRecorded.turn_id` of an
injection is a task, thought or tick id, and it becomes `Thought.as_of_turn_id` and a task's
`origin_turn_id` (`reflection_loop.py:104`, `reflection_tools.py:196,209`).

**Consequence.** After a reload or a pause between conversations, System 2's thoughts fail to
store and never reach Jarvis; the first answer after a reload forgets the conversation's context.

**Files.** Contracts (wave 1): `contracts/ports/responder_port.py`. Brain (wave 2):
`brain/responder.py`, `brain/brain.py`. Turns (wave 2): `turns/interjection.py`. Reflection (wave
2): `reflection/reflection_loop.py`, `reflection/reflector.py`. App (wave 3):
`app/jarvis_app.py`.

**After.**
- `ResponderPort.inject(injection, conversation_id)`; `Interjection._run` obtains it with
  `await self._recorder.conversation(started_ts)` before the inject. The responder binds the
  exchange to it and sets `_origin` to `(conversation_id, None)` when the conversation changed.
- `Responder.restore(state, conversation_id)` and `Brain.restore(state, conversation_id)` set
  `_origin = (conversation_id, None)`; `Reflector.restore(state, conversation_id)` sets the loop's
  conversation id. `jarvis_app.py` passes `resume.conversation_id`.
- `ReflectionLoop`: a task result that arrives while no conversation is open starts no pass and is
  logged at INFO ("Reflection drops the result of {task_id}: its conversation ended").
  `_as_of_turn_id` follows the turn id of the latest assistant `TurnRecorded` of the conversation.

**Tests.** `tests/reflection/test_reflection_loop.py`: a System 2 task result after
`ConversationEnded` starts no pass; `restore(state, "C-1")` followed by a task result passes a
thought stored under `C-1`; `as_of_turn_id` equals the latest assistant turn id.
`tests/brain/test_responder.py`: an inject before any turn publishes `ExchangeRecorded` under the
given conversation id; after `restore(state, "C-1")` an early reply's context takes the queued
thoughts of `C-1`. `tests/turns/test_interjection.py`: the inject receives the clock's conversation
id.

### F11. A reload drops the room lines System 2 has yet to read (SHOULD, reasoned)

**Today.** `Reflector.snapshot` saves the session history, the queued thoughts and the
subscriptions (`reflector.py:82-87`); `RoomLog.pending()` and the gathered `[Reflection]` notes
stay behind. `ReloadWatch` waits for the turn controller only, so a pass can be in flight.

**Consequence.** After a reload, System 2 never reads the exchange just before it.

**Files.** Contracts (wave 1): `contracts/records/handover_state.py`. Reflection (wave 2):
`reflection/reflector.py`, `reflection/reflection_loop.py`, `reflection/room_log.py`.

**After.** `HandoverState` gains `room: list[str] = []`, docstring: "`room` holds the reflective
self's unread room lines and gathered notes." `snapshot()` stores the notes, then the pending room
lines; `restore()` appends them to the log so the next pass sends them.

**Test.** `tests/reflection/test_reflector.py`: append lines, snapshot, restore into a new
`Reflector`, trigger; the pass message holds them.

### F12. A failed pass hides the thoughts it already passed (MUST, reasoned)

**Today.** `pass_thought` stores, queues and publishes during the pass; on
`ConnectionTroubleError`, `UsagePausedError` or cancellation `_run_pass` returns before noting the
passed thoughts into the history (`reflection_loop.py:159-177`), keeps the cursor, and the session
is dropped (`reflection_session.py:75-77`). The next pass resends the same lines to a fresh session
whose seed lacks "you passed ...".

**Consequence.** System 2 passes the same correction again and Jarvis says it twice.

**Files.** `reflection/reflection_loop.py`.

**After.** The thoughts a pass passed are noted into the session history in every outcome (a
`finally` around the think). The cursor rule stays.

**Test.** `tests/reflection/test_reflection_loop.py`: a fake session that calls `pass_thought` and
then raises `ConnectionTroubleError`; the history holds the "you passed" line, and the next pass's
seed carries it.

### F13. Closing the loop can start a pass after its cancel (SHOULD, reasoned)

**Today.** `ReflectionLoop.close` cancels the pass, then drains the subscription
(`reflection_loop.py:84-91`); a queued `ExchangeRecorded` starts a new pass during the drain, which
reopens a session after `session.close()`.

**Consequence.** A Claude CLI process stays open at shutdown or reload.

**After.** `close()` closes the subscription, awaits the runner, then cancels the pass, then closes
the session. Docstring: "Stops reading events, cancels the pass in flight and closes the session."

**Test.** `tests/reflection/test_reflection_loop.py`: an `ExchangeRecorded` published just before
`close()` leaves no pass task running and opens no session after close.

### F14. A fate after the conversation's end or a reload goes unwritten (SHOULD, reasoned)

**Today.** `ThoughtQueue.resolve` writes only for ids in `_passed` (`thought_queue.py:65-68`);
`expire` clears `_passed` (`:76`) and `restore` fills it with the queued thoughts only (`:29-32`).

**After.** `resolve` writes the fate for every id and returns the thought when it is known, for the
`[Reflection]` line. Docstring: "Writes `fate` and `turn_id` for the thought and returns it when
this queue passed it in the current conversation."

**Test.** `tests/reflection/test_thought_queue.py`: after `expire`, `resolve` still writes the fate.

### F15. The room log repeats the same context lines every turn (SHOULD, reasoned)

**Today.** Each turn's exchange carries every `[Task]` line of the turn context (`delivered: ...`,
the finished tasks of the last 24 h, `nothing running`) and the `[Context]` lines
(`responder.py:529`, `context_assembler.py:186-196`), so each pass resends them.

**Consequence.** System 2 rereads the same lines every pass; its context grows for nothing.

**Files.** `reflection/room_log.py`.

**After.** `RoomLog.append` keeps a `[Context]`, `[Task]`, `[Memory]` or `[Hearing]` line only when
the same line is absent from the conversation's log; every speech, `[Action]` and `[Said aloud]`
line is kept. Docstring: "`append` adds lines at the end; a context, task, memory or hearing line
already in the log is kept once."

**Test.** `tests/reflection/test_room_log.py`: the same `[Task]` line twice yields one; the same
`[Person: Maya]` line twice yields two.

### F16. Side notes ride only with spoken and typed turns (SHOULD, reasoned)

**Today.** `inject()` sends `EMPTY` context (`responder.py:405`), so `[Background thought]` lines
wait while System 1 tells a task result. `docs/PLAN_ROUND6.md` 3.1 step 7: a side note "waits for
System 1's next turn of any kind".

**Files.** `brain/context_assembler.py`, `brain/responder.py`.

**After.** New `ContextAssembler.thoughts(conversation_id) -> TurnContext`: "Returns the thought
lines of the queued thoughts of the conversation as a turn context." `inject()` uses it as the
query's context, with F6's absorbed rule.

**Test.** `tests/brain/test_responder.py`: a queued background thought reaches the context of an
`inject()` and becomes `absorbed`.

### F17. `[Said aloud]` of a steered reply holds sentences nobody heard (SHOULD, reasoned)

**Today.** `_query` records every sentence it yielded as said (`responder.py:597-602`); in the app
the voice hands each sentence to synthesis at once, so the steer's boundary stop
(`spoken_reply.py:186-190`) cuts sentences that the exchange (System 2's room log) and the
handover lines already list as `[Said aloud]`. A `<|nothing|>` steer answer joins the previous
query's text in `mind()` (`responder.py:373`) and passes the check at `:620`, so the control token
reaches `[Said aloud]`.

**Consequence.** System 2 reasons about words the room never heard and can pass a correction of a
sentence that was cut.

**Files.** Contracts (wave 1): `contracts/ports/responder_port.py` (`heard`). Brain (wave 2):
`brain/responder.py`, `brain/exchange.py`. Turns (wave 2): `turns/spoken_reply.py`,
`turns/commit_sequence.py`, `turns/interjection.py`.

**After.** `ResponderPort.heard(text)`: "Sets the `[Said aloud]` text of the query the latest steer
cut to `text`, the words the room heard." `SpokenReply` takes `on_heard: Callable[[str], None]`
and calls it once per cut segment with that segment's `text_spoken` when its `say` returns, and in
`close()` for a cut segment still open. The responder keeps the exchange of each cut query open
until `heard` arrives, then replaces that query's `[Said aloud]` line in the exchange and in the
handover lines; `Exchange` publishes once the generation ended and every cut query has its heard
text. `_said` leaves out every chunk that carries `<|nothing|>`.

**Tests.** `tests/brain/test_responder.py`: steer, then `heard("The paper is from 2021.")`; the
`ExchangeRecorded` said lines are the heard text and the repair; the exchange waits for `heard`.
`tests/brain/test_exchange.py` (new file, F21): the publish waits for every cut query's heard text.
`tests/turns/test_spoken_reply.py`: `on_heard` receives the cut segment's spoken text.

### F18. Dead code (verifier A)

Delete, with their tests:
- `Responder.prepare` and `_prepared` (`responder.py:148,332-344,504,513-522`; keep the
  `for_turn` call of `_exchange`), the test
  `tests/brain/test_responder.py::test_a_prepared_context_answers_the_turn_of_its_conversation`.
- `thought_lines.second_thought_line` (F4).
- `ReflectionSession.interrupt` (`reflection_session.py:86-90`) and any test of it.

### F19. `memory/__init__.py` exports one class; `StoredThought` in its own file (MUST; verifier B)

**Files.** `src/jarvis/memory/__init__.py`, `src/jarvis/memory/thought_repository.py`, new
`src/jarvis/memory/stored_thought.py`, `src/jarvis/contracts/literals.py` (gains `ThoughtOutcome`
and `ThoughtTarget`), import lines in `reflection/thought_queue.py`, `reflection/reflector.py`,
`reflection/calibration.py`, `lessons/thought_label.py`, `lessons/capture_pass.py`, new
`tests/memory/test_stored_thought.py`.

**After.** `memory/__init__.py` exports `MemoryStore` only. `StoredThought` lives in
`memory/stored_thought.py` with its docstring unchanged except "Denis's reaction" becomes "the
owner's reaction". The two literals move to `contracts/literals.py` and are exported from
`jarvis.contracts`. Callers import `ThoughtStore` from `jarvis.memory.thought_repository`.

**Test.** `tests/memory/test_stored_thought.py`: a row dict with fate, outcome and target validates;
an unknown outcome raises `ValidationError`.

### F20. Documentation voice (MUST; verifier B)

Rewrite each sentence in the positive, present tense (section 2.5 of the finish plan):
`brain/responder.py:73-74`, `turns/turn_controller.py:75-76` (replaced by F9's text),
`character/turn_signal_detector.py:23`, `workers/worker_pool.py:28`, `ui/status_line.py:28`,
`docs/ARCHITECTURE.md:2396`. Each agent greps its own files with the command of section 4b step 4
of the finish plan and fixes every hit in a comment, docstring or document.

### F21. Six modules without mirrored tests (SHOULD; verifier B)

| Module | New test file | What it asserts |
|---|---|---|
| `brain/early_reply.py` | `tests/brain/test_early_reply.py` | `covers` true for a prefix in other case and punctuation, false for a diverging word; `words` joins runs in order; a new `EarlyReply` has an unresolved `hold` |
| `brain/exchange.py` | `tests/brain/test_exchange.py` | publishes once after `bind` and `end` in either order; `always=False` with nothing said publishes nothing; F17's wait for heard texts |
| `signals/thought_lines.py` | `tests/signals/test_thought_lines.py` | F4 |
| `turns/spoken_reply.py` | `tests/turns/test_spoken_reply.py` | units reach speech in order; a steer drops queued units; F5 outcomes; F8; F9 `streaming`; F17 `on_heard` |
| `lessons/thought_label.py` | `tests/lessons/test_thought_label.py` | valid label parses; `quote` defaults to None; an unknown target raises |
| `sdk/tool_started.py` | `tests/sdk/test_tool_started.py` | carries the tool name; equality by value |

### F22. Calibration constants in config (MAY; verifier B)

**Files.** `reflection/calibration.py`, `config/reflection_config.py`, `config/jarvis.yaml`,
`tests/reflection/test_calibration.py`, `tests/config/` (where the reflection config is tested).

**After.** `MAX_RULES` becomes `reflection.max_rules: 8` (`PositiveInt`; docstring of
`ReflectionConfig`: "`max_rules` is the number of System 2 rules its session prompt lists"). The
cases split into the three groups the code names (`GROUPS = ("Good", "Bad", "Missed")`), and each
group takes `max_cases // len(GROUPS)`; `CASE_GROUPS` is deleted.

**Test.** `tests/reflection/test_calibration.py`: with `max_rules: 2`, two rules are listed.

### F23. The mute and `<|nothing|>` rule stated once (MAY; verifier B)

**Today.** `config/prompts/PARADIGM.md:63-66` (part `## Mind`) and
`config/prompts/responder.md:64-67` (part "Stepping back") both state: speech meant for someone
else, reply `<|nothing|>` and call `mute`.

**After.** The full rule stays in `responder.md` "Stepping back". `PARADIGM.md` `## Mind` keeps one
sentence on what `<|nothing|>` is: "`<|nothing|>` is your whole reply when you choose silence; your
instructions name when." Every line stays positive; `uv run pytest -q tests/personality` passes,
including `test_prompt_phrasing.py`.

### F24. Stale live SDK tests (MUST before the sdk run)

Each test fails on the current code before it reaches Claude. The agent first runs each file alone
with `uv run pytest -q -m sdk <file>` (one process at a time, section 2.6 of the finish plan),
quotes the error, updates the test to the current contract, and reruns it once:

- `tests/app/test_live_text_mode.py:13`: the non-blocking text read; read through
  `os.read(process.stdout.fileno(), 65536)` and decode, or the form the error shows.
- `tests/brain/test_live_responder.py:38`: `Brain(...)` takes eight positionals then keywords
  (`brain/brain.py:50-66`); the test name and print say "Opus mind": System 1 is the responder at
  its configured model.
- `tests/sdk/test_live_gateway.py:29`: role `bridge` is absent from `Role`
  (`contracts/literals.py:69-81`); use `responder`.
- `tests/turns/test_live_speaker_runs.py:110`: `JarvisTools` takes `on_action` and `Responder`
  takes `voice` (compare `tests/brain/test_responder.py:148-195`).
- `tests/heartbeat/test_live_heartbeat.py`: flaky; run it three times, quote the outcomes, and make
  the assertion test the tick's recorded behaviour, never the model's wording.

### F25. The portrait pass cuts the model's draft (MUST; open list)

**Today.** `character/portrait_pass.py:130` joins `draft.sentences[:3]`.

**After.** It joins every sentence of the draft. Test in `tests/character/test_portrait_pass.py`: a
draft of five sentences reaches the injection line whole.

### F26. `JarvisTui.on_unmount` before mount (MUST; open list)

**Today.** `ui/jarvis_tui.py:251` closes `self._subscription`, set only in `on_mount` (`:242`).

**After.** `__init__` sets `self._subscription: Subscription | None = None`; `on_unmount` closes it
when set. Test in `tests/ui/test_jarvis_tui.py`: unmounting an app whose mount never ran raises
nothing.

### F27. Fates when the turn write fails (MUST; verifier A)

Covered by F5: the fate step runs after the record attempt in every outcome.

### F28. System 1 accepts false second thoughts (measured; wave 5, Denis decides)

`research/notes/system2_measure.md` M4/M5: System 1 declined 0/12 true and 4/12 false second
thoughts and spoke the false value in 3 of 8 false replies; System 2 raised a false second thought
on 2/20 clean conversations. The remedy is prompt wording (System 1 weighing the grounds against
the lines in front of it, System 2's bar), a question of character and taste. Wave 5 runs only with
Denis's go.

### F29. Expected red tests between waves

After wave 1, tests that exercise the changed ports through the old signatures fail until wave 2
(for example `tests/turns/test_interjection.py`, `tests/brain/test_responder.py`). The wave 1 check
runs only the wave's own test directories; the wave 2 check runs the full touched set.

## 5. Waves

Each agent: name, files it owns (it edits nothing else), fixes, done gate. Agents post
`<name> claims <path>` on `research/BOARD.md` under a new heading "Round 6 fixes" before editing.
Every agent loads `coding-skill`; Quick, Relay2 and Ponder2 also load `landau-thinking`. Agents run
on Opus; Tidy and Wire may run on Sonnet. The brief template is section 5 of
`docs/PLAN_ROUND6_FINISH.md`, with the report limit of 250 words.

### 5.1 Wave 1: contracts and foundations (five agents in parallel)

| Agent | Files | Fixes | Done gate |
|---|---|---|---|
| **Contract** | `contracts/events/thought_resolved.py`, `contracts/ports/thought_port.py`, `contracts/ports/responder_port.py`, `contracts/records/handover_state.py`, `contracts/literals.py`, `contracts/__init__.py`, `tests/contracts/*` | F5 (event), F6 (port), F10 (port), F11 (state), F17 (port), F19 (literals) | `uv run pytest -q tests/contracts` |
| **Socket** | `sdk/sdk_session.py`, `tests/sdk/test_sdk_session.py`, `tests/sdk/test_tool_started.py` | F1, F21 (tool_started) | `uv run pytest -q tests/sdk` |
| **Vault7** | `memory/schema.sql`, `memory/migrator.py`, `memory/__init__.py`, `memory/thought_repository.py`, `memory/stored_thought.py`, `tests/memory/*`, `docs/ARCHITECTURE.md`, import lines only in `reflection/thought_queue.py`, `reflection/reflector.py`, `reflection/calibration.py`, `lessons/thought_label.py`, `lessons/capture_pass.py`, `tests/lessons/test_thought_label.py` | F2, F19, F20 (`ARCHITECTURE.md:2396`), F21 (thought_label) | `uv run pytest -q tests/memory tests/lessons tests/reflection` |
| **Lines** | `signals/signal_parser.py`, `signals/signal_renderer.py`, `signals/thought_lines.py`, delete `brain/thought_lines.py`, import line only in `brain/context_assembler.py`, `tests/signals/*` | F3, F4, F18 (second_thought_line), F21 (thought_lines) | `uv run pytest -q tests/signals tests/brain/test_context_assembler.py` |
| **Tidy** | `character/portrait_pass.py`, `character/turn_signal_detector.py`, `workers/worker_pool.py`, `ui/status_line.py`, `ui/jarvis_tui.py`, `config/prompts/PARADIGM.md`, `config/prompts/responder.md`, `tests/character/test_portrait_pass.py`, `tests/ui/test_jarvis_tui.py`, `tests/personality/*` | F20 (four files), F23, F25, F26 | `uv run pytest -q tests/character tests/ui tests/personality tests/workers` |

Every agent's gate also includes `uv run ruff check src tests tools` clean on its files and
`uv run python -c "import jarvis.app, jarvis.cli"`.

### 5.2 Wave 2: the two selves and the turns (three agents in parallel)

| Agent | Files | Fixes |
|---|---|---|
| **Quick** | `brain/responder.py`, `brain/early_reply.py`, `brain/exchange.py`, `brain/context_assembler.py`, `brain/turn_context.py`, `brain/brain.py`, `tests/brain/*` (the live test excepted) | F5, F6, F10, F16, F17, F18 (prepare), F20 (`responder.py:73-74`), F21 (early_reply, exchange) |
| **Relay2** | `turns/turn_controller.py`, `turns/interjection.py`, `turns/spoken_reply.py`, `turns/commit_sequence.py`, `turns/reply_runner.py`, `turns/turn_recorder.py`, `tests/turns/*` (live tests excepted), `tests/turns/fakes.py` | F5, F7, F8, F9, F10, F17, F20 (`turn_controller.py`), F21 (spoken_reply), F27 |
| **Ponder2** | `reflection/reflection_loop.py`, `reflection/room_log.py`, `reflection/reflection_session.py`, `reflection/reflector.py`, `reflection/thought_queue.py`, `reflection/calibration.py`, `config/reflection_config.py`, `config/jarvis.yaml` (section `reflection:` only), `tests/reflection/*`, `tests/config/*` | F5, F6, F10, F11, F12, F13, F14, F15, F18 (interrupt), F22 |

Done gate for each: `uv run ruff check src tests tools` clean; the import check; its own test
directories pass (`tests/brain`, `tests/turns`, `tests/reflection tests/config` respectively).
Quick and Relay2 share the `ResponderPort` contract of wave 1: Relay2 updates `FakeResponder` in
`tests/turns/fakes.py` (`inject(injection, conversation_id)`, `heard(text)`), Quick implements it in
`Responder`.

### 5.3 Wave 3: wiring and live tests (one agent)

| Agent | Files | Fixes |
|---|---|---|
| **Wire** | `app/jarvis_app.py`, `tests/app/*`, the five live test files of F24 | F10 (restore calls, `Brain` and `Responder` receiving the `ThoughtPort`), F24 |

Done gate: ruff clean; the import check; `uv run pytest -q tests/app`; each live test run alone
once after its update, with its output quoted.

### 5.4 Wave 4: full suite and verification (orchestrator)

1. Run and keep the exact output:
   ```
   uv run ruff check src tests tools
   uv run pytest -q
   uv run pytest -q -m sdk
   ```
2. Launch the same **two verifiers** as section 4 step 4 of `docs/PLAN_ROUND6_FINISH.md`: fresh
   context, the same brief, the strongest model, no knowledge of each other or of earlier
   conclusions, the forced last line `VERDICT: ship` or `VERDICT: do not ship — <defect>`. Their
   briefs add:
   - **Requirements added:** every fix of section 4 of this document, F28 excepted.
   - **Verifier A** also hunts: a steer whose answer is read by a drain (F1); a thought taken and
     lost (F6, F7, F9); a fate written twice, never, or with the wrong turn (F5, F14); a pass with
     an empty conversation id (F10); a duplicate thought after a failed pass (F12); a session
     opened after close (F13); `[Said aloud]` holding unheard words (F17); a turns row rejected by
     a CHECK (F2), and a migration losing a row or desynchronising `turn_fts`.
   - **Verifier B** also checks: `memory/__init__.py` exports one class; every new class in its
     own file; every file of F21 present; the documentation-voice grep clean on the diff; config
     values in config (F22); each prompt rule stated once (F23).
3. Extract both verdict lines before writing anything; check the load-bearing claim of every
   blocking finding against the code yourself.
4. **Stop** and report (section 7).

### 5.5 Wave 5: System 1's weighing of second thoughts (after Denis's go)

One agent, **Weigh**, owns `config/prompts/PARADIGM.md` (part `## Mind`, the `[Second thought]`
paragraph), `config/prompts/reflect.md`, `tests/personality/*`. It proposes the wording to you
first; you show it to Denis; after his yes it edits, then reruns M4 exactly as
`research/notes/system2_measure.md` describes (same 40 conversations, interleaved, 60 s per call,
spend cap 8 dollars, one process) and appends the result as a new section.

### 5.6 The check after each wave

Apply section 4b of `docs/PLAN_ROUND6_FINISH.md` to the wave's diff: the files changed against the
wave's table (a file outside it is a deviation to report), every diff read in full, the grep of
added lines for section 0c patterns, the documentation-voice grep, one class per file and mirrored
tests, the wave's test command run by you with its last line quoted, and no process left
(`ps -Ao pid,command | grep -E "jarvis|python" | grep -v grep`). Also, per wave:

- **Wave 1:** `uv run pytest -q tests/memory/test_database.py tests/memory/test_migrator.py
  tests/signals tests/sdk` green; `grep -rn "from jarvis.memory import" src` shows only
  `MemoryStore`.
- **Wave 2:** `uv run pytest -q tests/brain tests/turns tests/reflection tests/config` green;
  `grep -rn "_await_fate\|def prepare\|second_thought_line\|CASE_GROUPS\|MAX_RULES" src` returns
  nothing.
- **Wave 3:** `uv run pytest -q tests/app` green and the five live outputs quoted.

When an agent reports a failing test outside its files, follow section 4c of the finish plan.

## 6. Proof of done

- `uv run ruff check src tests tools` prints `All checks passed!`.
- `uv run pytest -q` reports zero failures, and no `AttributeError` from `on_unmount` appears in
  its output.
- `uv run pytest -q -m sdk` reports zero failures.
- `uv run python -c "import jarvis.app, jarvis.cli"` imports.
- The steer probe of F1, rerun from the scratchpad against the fixed code, prints the repair in
  `units`.
- Both verifiers have reported.

## 7. Final report to Denis

At most half a page, in this order:

1. The three commands of 5.4 step 1 with their last lines quoted.
2. A table: fix id, status (done, deviated, open), the test that proves it (file::name).
3. Both verdict lines verbatim, then each finding with `file:line`, labelled confirmed or
   unconfirmed by your own check.
4. Every deviation from this plan and every judgement call, as questions where they touch vision,
   character or taste.
5. The wave 5 question: whether to tune System 1's weighing of second thoughts now.
