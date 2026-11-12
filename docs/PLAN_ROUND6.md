# Plan: round 6, two speeds of one mind

Synthesis of `research/notes/system1_design.md` (Quick), `system2_role.md` (Reflect),
`system2_pace.md` (Pace) and `system2_learning.md` (Mirror2), with Denis's decisions of
2026-11-12, which take precedence over the notes. For discussion with Denis before any code;
`docs/ARCHITECTURE.md` changes after he agrees.

## 1. Vision

Jarvis is one mind with two speeds. System 1, the quick self, is one Claude session per
conversation that hears each turn, decides, calls its tools and writes the words the room hears,
spoken as written; it runs on Haiku at medium effort, with model (Haiku or Sonnet) and effort
(medium or high) in config. System 2, the reflective self, runs on Opus at medium effort and stays
silent. It starts the moment System 1's generation ends, so it thinks while Denis listens; it reads
what is new in the room, researches with its own tools and its own workers, and reaches System 1
through one tool, `pass_thought`. System 1 knows itself as one mind: a serious thought arrives as
its own `[Second thought]` and steers it at once; a side note arrives as a `[Background thought]`
that rides with the next turn. System 1 keeps memory consolidation as today; System 2 calibrates
its bar from Denis's reactions to what System 1 said on its behalf. Every spoken word has one
author, System 1.

Generating principle: **System 2 reaches the room only through `pass_thought`, and System 1 judges
every thought it receives with the whole conversation in view.** Everything else System 2 writes
stays in its own session.

## 2. Conflicts between the notes and their resolution

| # | Conflict | Resolution |
|---|---|---|
| 1 | Reflect puts System 1's thinking in System 2's log as `[Thinking]` and plans a measurement of its value; Quick drops thinking. | Denis: System 2 reads System 1's words, context, tool calls and results. Thinking is undisplayed and unstreamed for every role. `[Thinking]` and Reflect's measurement 7.3 leave the design. |
| 2 | Reflect gives System 2 read-only tools and routes research through a note asking System 1 to start a task. | Denis: System 2 runs its own workers. One `WorkerPool` serves both selves; `TaskRequest.started_by` (`quick`, `reflection`) routes each result. System 1 sees and is told its own tasks. System 2 lists and reads every task in the system. `cancel_task`, memory writes, people changes and every other deed stay with System 1. |
| 3 | Pace triggers a pass on every `WorkerEvent`; Reflect's passes follow System 1 replies. | Denis: a pass starts at the end of every System 1 generation, at the end of every task System 2 started, and at the end of every System 1 task System 2 subscribed to. Each worker's full result goes straight into the receiving self's context. Every trigger message carries the running-task tally. |
| 4 | Reflect's output is `<|nothing|>` or one JSON item with a `withdraw` class; Pace's is a latest-wins slot. | Denis: System 2 has one outward tool, `pass_thought(level, text, grounds)`. A pass that calls it passes a thought; a pass that leaves it uncalled passes nothing. Every other word System 2 writes stays private. A passed thought stays passed. The slot, the JSON reply, `withdraw` and System 2's `<|nothing|>` leave the design. |
| 5 | Pace delivers a correction at 1 s idle through the proposal gate, or with the next user turn. | Denis: a `[Second thought]` steers System 1 at once. While System 1 runs (text or tool loop), `Responder.steer` interrupts the run, drains it and sends the thought as the next query, after the playing sentence; while System 1 is still, it starts the next iteration (`Responder.inject`). While Denis speaks, it rides with his turn. The proposal gate keeps worker results and the heartbeat. |
| 6 | Quick delivers a note through `Responder.note(text)`; Pace reads it from the slot. | Side notes join a queue owned by the reflection component. `ContextAssembler.for_turn` takes the queue, merges its notes into one `[Background thought]` line and lists their ids in `injected_ids`. A side note triggers no reply. |
| 7 | Reflect has System 1's handover read from the shared `RoomLog`. | Denis: both selves keep today's handover (500,000 tokens, carry 128,000, force at 800,000). `RoomLog` is System 2's input alone. `RollingHandover` moves to `sdk/` and serves both sessions. |
| 8 | Pace records `reflection_ids`; Mirror2 uses `injected_ids`. | `injected_ids`, the existing column. A turn System 1 speaks on a second thought carries `end_of_turn_mode="repair"`. |
| 9 | Three outcome vocabularies: Reflect's fate line, Pace's resolutions, Mirror2's reaction labels. | Two layers. Delivery fate, set live by code: `voiced`, `declined` (System 1 replied `<|nothing|>`), `absorbed` (rode Denis's turn, or a side note in context), `expired` (never reached a turn). Reaction label, set at conversation end by the lessons capture: Mirror2's outcome and target. System 2 reads each fate change as a `[Reflection]` line in its next trigger message. |
| 10 | Mirror2 asks whether timing reactions feed Pace as counts or lessons. | Counts, in the bar line and the reflection log; the cadence guards are tuned from the log, as turn-taking values are tuned from logged pauses. |
| 11 | Reflect's input carries `[Unspoken]`. | System 1 speaks as written; `[Unspoken]` retires with the voice. A barge-in cut reaches System 2 in its next message as an interrupted `[Said aloud]` line. |
| 12 | Reflect asks whether a final pass runs at `ConversationEnded`. | Conversation end, usage pause and shutdown cancel the pass in flight; queued side notes become `expired`. |
| 13 | Pace listens to `TurnRecorded`; Reflect needs the context lines, actions and memory ids. | One event, `ExchangeRecorded`, published by the responder when System 1's generation ends (text and tools), ahead of playback's end, carrying the exchange's rendered lines. While System 1 is muted it generates nothing, so System 2 receives nothing new. |
| 14 | Quick releases the first clause to speech after 4 words. | Denis: wording is shaped by the prompt. One line keeps the first sentence short, stated in words; `Voice.speak` releases whole sentences. |
| 15 | Reflect and Quick name the lines `[Correction]` and `[Note]` and tell System 1 they come from its reflection. | Denis: System 1 knows of no second agent. Its lines are its own thoughts, `[Second thought]` (serious) and `[Background thought]` (side note). System 2's prompt and tool call the levels `second` and `background`. |
| 16 | Quick and Pace leave System 1's `<|nothing|>` open-ended for injections. | Denis: System 1's prompt states two cases, briefly: speech meant for someone else, and a second thought that says only what Jarvis already realised or said. |

## 3. The architecture, turn by turn

### 3.1 A spoken turn

1. **Pause onset.** `UtteranceTracker` calls `Responder.anticipate(heard)`: System 1's query starts
   with the speaker runs heard so far; its events queue and its tool calls wait on `hold`. A
   changed partial re-anticipates when its words fall outside `covers(early.words, new)`.
2. **Commit.** `CommitSequence` calls `Responder.mind(turn)`, which adopts the early reply when its
   words cover the committed words and otherwise withdraws it and starts fresh. The turn context
   is today's (`[Context]`, speech lines, `[Memory]`, `[Task]` for System 1's own tasks,
   `[Hearing]`, `[Style]`) plus the queued thoughts: second thoughts that waited while Denis spoke,
   and the side notes merged into one `[Background thought]` line. Each becomes `absorbed`.
3. **Reply.** System 1 thinks (adaptive, display unset), writes text and calls tools. Its prompt
   keeps the first sentence short: "The first sentence of an answer is a short one, so your voice
   starts at once." `Voice.speak` releases each complete sentence as a `SpokenClause`; a
   `ToolStarted` event releases the sentence before a tool call. Text reaches TTS as written.
4. **Generation ends.** When the last text and tool result of the reply are in, the responder
   publishes `ExchangeRecorded(conversation_id, turn_id, lines)`, while playback continues.
   `TurnRecorder` writes the turns; `injected_ids` lists memories, rules, gists and thought ids.
5. **Reflection pass.** `ReflectionLoop` appends the lines to the `RoomLog` and starts a pass at
   once, or sets the dirty flag when one runs (one follow-up pass covers everything up to the
   newest line). The pass message holds `lines[cursor:]`, the `[Reflection]` fate lines and the
   `[Tasks]` tally. System 2 reasons, may call its tools, and calls `pass_thought` when something
   is worth passing. Typical pass 3.5-7.5 s, mostly while Denis listens to the reply.
6. **A second thought.** `TurnController` routes it by state:
   - Denis speaking or paused (`user_speaking`, `user_paused`, `user_thinking`): it waits in the
     queue and rides with his turn (step 2).
   - System 1 running, in text or in a tool loop: `Responder.steer(injection)` calls
     `interrupt()`, drains the interrupted run through `receive_response()` to its
     `ResultMessage` (`terminal_reason` `aborted_streaming` or `aborted_tools`), and sends the
     second thought as the next query. The sentence already playing finishes; the unplayed rest
     of the answer is dropped; Jarvis continues with the repair. A tool call that completed
     before the interrupt stays done and appears as an `[Action]` line; the assistant turn
     records what was said aloud.
   - System 1 still (idle, or its audio still playing): `Interjection` runs
     `Responder.inject(second_thought)` at once in `interjecting`; its clauses queue behind any
     audio still playing, with barge-in active.
   System 1 voices the repair in its own words (`voiced`, `end_of_turn_mode="repair"`) or replies
   `<|nothing|>` (`declined`, no assistant turn).
7. **A side note.** It joins the queue and waits for System 1's next turn of any kind.

### 3.2 Workers

- **System 1's task.** `WorkerEvent(done)` becomes a proposal through the gate as today; at 1 s
  idle `Responder.inject` hands System 1 a `[Task]` line with the worker's `speech` and `detail`
  whole, and System 1 tells what matters now or leaves the task still to tell. That reply ends a
  generation, so System 2 sees it in its next pass.
- **System 2's task.** `start_task` in System 2's tools records `started_by="reflection"`. Its
  `WorkerEvent(done)` or `failed` goes to System 2 alone: the loop renders a `[Task]` line with the
  full answer and starts a pass. System 1's lines and tools leave these tasks out.
- **A subscribed task.** `subscribe(task_id)` on a System 1 task makes its result also start a
  System 2 pass with the full answer, beside System 1's own delivery.
- **The tally.** Every pass message opens with `[Tasks]` lines for each running or queued task:
  id, question, kind and effort, status, since when, started by whom (`you` or `the quick self`),
  subscribed or not. System 2's prompt states that the tally is a snapshot taken when the message
  was sent and that `tasks()` and `task_result(task_id)` give the exact state.

### 3.3 What each self sees

| | System 1 | System 2 |
|---|---|---|
| Session prompt | today's: constitution, `## Mind` part, `responder.md`, body, home, `[Core]`, `[Index]`, character | constitution byte for byte, common paradigm, `## Reflection` part, `reflect.md`, `[Core]`, `[Index]`, owner principles, the calibration block (its `reflection` rules, up to 6 cases, the bar line) |
| Each message | today's turn context plus `[Second thought]` and `[Background thought]` lines | `[Tasks]` tally, `[Reflection]` fate lines, then the room's delta: `[Context]` changes, speech lines, `[Hearing]`, new `[Memory]` ids, the `[Task]` lines System 1 read, `[Action]` per tool call with result, `[Said aloud]`; or a `[Task]` line with a full result |
| Tasks | its own: `[Task]` lines, `task_status`, `cancel_task` | every task: `tasks()`, `task_result(task_id)`, `subscribe(task_id)`, `start_task` (count-capped) |
| Other tools | today's `jarvis` tools | `pass_thought(level, text, grounds)`, `recall_deep`, wiki `Read`/`Glob`/`Grep` under `WikiConfinementHook` and `ToolBudgetHook` |
| Thinking | its own, private | its own, private; System 1's thinking is outside its view |
| Reaches the room | speech, tasks, memory markers, people, mute | `pass_thought` |
| Handover | `RollingHandover` at 500k | `RollingHandover` at 500k; its lines are the messages and the thoughts it passed |
| Rotation | fresh session at `ConversationEnded` | fresh session at `ConversationEnded`, cursor 0, subscriptions cleared |

### 3.4 Paradigm lines

System 1's lines, in the `## Mind` part, are its own thoughts:

- `[Second thought]`: something you realised in the background about what you already said or
  did, with what bears it out. Weigh it against the whole conversation and its grounds. When both
  bear it out, say the changed fact, name, number or yes or no once, in your own words, as a
  person repairs ("Actually, I had that wrong: it's 2019"), and take any action it calls for
  yourself. Form: `[Second thought]: on your line "The paper is from 2021": it is from 2019 (from
  the wiki page Methods/Smith2019.md, line 3).`
- `[Background thought]`: points, connections or open threads you turned over in the background.
  Let them shape what you say and do wherever the talk touches them, as your own knowledge.
- `## Nothing`, stated briefly: reply `<|nothing|>` in two cases only: the speech is meant for
  someone else, or a second thought says only what you already realised or said.
- The first-sentence line: "The first sentence of an answer is a short one, so your voice starts
  at once."

System 2's lines, in the new `## Reflection` part: `[Action]` (a tool call of the quick self with
arguments and result), `[Tasks]` (the tally, a snapshot), `[Reflection]` (the fate of a thought it
passed). Its prompt states that `pass_thought` is its one channel to the quick self, that every
other word it writes stays with it, and how the quick self receives each level. The bar, from
Reflect with Denis's decision 4: level `second` is for something already said or done that is
wrong and matters to the person, and names outside grounds (a tool result, a stored record, a
person's own words in the lines); a doubt resting on its own reasoning is a `background` note; a
thought passed stays passed, so the bar for `second` sits high.

Removed: the `## Voice` part, `[Thinking]`, `[Unspoken]`, the voice's `[Intent]` rule.

## 4. Contracts

```python
class Thought(BaseModel):              # contracts/records/thought.py
    thought_id: str                    # "R" + new_id
    conversation_id: str
    level: Literal["second", "background"]
    text: str
    grounds: str | None                # required for "second" by the tool
    as_of_turn_id: str                 # the latest assistant turn System 2 had read
    fate: ThoughtFate                  # queued|voiced|declined|absorbed|expired
    created_ts: float

class Injection(BaseModel):            # contracts/records/injection.py
    kind: Literal["task", "second_thought", "heartbeat"]
    lines: list[str]                   # rendered signal lines
    source_ref: str                    # task id, thought id or heartbeat tick id

class ExchangeRecorded(Event):         # contracts/events/exchange_recorded.py; at generation end
    conversation_id: str
    turn_id: str
    lines: list[str]

class ThoughtPassed(Event):            # contracts/events/thought_passed.py
    thought: Thought

class ThoughtResolved(Event):          # contracts/events/thought_resolved.py
    thought_id: str
    fate: ThoughtFate

class ThoughtPort(Protocol):           # contracts/ports/thought_port.py
    def take(self, conversation_id: str) -> list[Thought]: ...   # every queued thought, oldest first
    def take_second(self, thought_id: str) -> Thought | None: ...
```

- `Responder.anticipate(heard)`, `withdraw()`, `mind(turn) -> AsyncIterator[AnswerUnit]`,
  `inject(injection) -> AsyncIterator[AnswerUnit]` (a `<|nothing|>` reply yields nothing and
  records nothing), `steer(injection)` (`interrupt()`, a drain to the aborted `ResultMessage`, then
  the injection as the next query, in text and tool loops alike; its reply streams through the
  running `mind` or `inject` iterator, and `CommitSequence` drops the unplayed clauses of the
  interrupted run while the playing clause finishes), `generating: bool`, `connection_line()`.
- `Voice.speak(units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]`, one clause per
  complete sentence.
- `JarvisTools(..., on_action: Callable[[str, dict, str], None])`: each handler reports
  `name, args, result`; the responder renders the exchange's `[Action]` lines.
- `SpeechProposal`: `injection: Injection` replaces `instruction` and `text`; sources stay
  `worker` and `heartbeat`.
- `TaskRequest.started_by: Literal["quick", "reflection"]`. `TaskPort` gains `all()`;
  `ContextAssembler.tasks`, System 1's `task_status` and the controller's worker proposals take
  `started_by == "quick"`.
- `EndOfTurnMode` gains `repair`. `Role` gains `reflect`, loses `voice`. `SignalTag` gains
  `Action`, `SecondThought`, `BackgroundThought`, `Reflection`, `Tasks`; loses `Thinking`,
  `Unspoken`.
- `ThoughtStore` (memory): `add(thought)`, `set_fate(thought_id, fate)`,
  `for_conversation(conversation_id)`, `recent(n)`; table `thoughts`, schema version 6.
- Config: `responder.effort: medium|high`, `responder.connection_line`; `reflection.effort:
  medium|high` (medium), `max_turns: 8`, `reads_per_pass: 4`, `max_thoughts_per_pass: 2`,
  `max_second_thoughts_per_hour: 6`, `max_tasks_per_conversation: 2`, `bar_window: 30`,
  `max_cases: 6`, handover values as the responder's; `claude.roles`: `responder: haiku`,
  `reflect: opus`. The counts are runaway guards, tuned from the reflection log.

## 5. Work packages

Each package lists its files; tests mirror them under `tests/`. Every wave ends with
`uv run ruff check src tests` clean and `uv run pytest -q` green. Implementers load
`coding-skill`; file edits go through Read, Write and Edit.

### Wave 1 (contracts, storage, measurements)

- **WP1 Contracts and config.** `contracts/records/thought.py`, `injection.py`,
  `contracts/events/exchange_recorded.py`, `thought_passed.py`, `thought_resolved.py`,
  `contracts/ports/thought_port.py`, `contracts/literals.py` (additions only), the contracts
  indexes, `config/reflection_config.py`, `config/responder_config.py`, `config/claude_config.py`,
  `config/jarvis_config.py`, `config/jarvis.yaml`. Additive in this wave: removals land with the
  package that deletes their last user.
- **WP2 Thought store.** `memory/schema.sql` (table `thoughts`, version 6), `memory/migrator.py`
  (the version-6 step), `memory/thought_repository.py`, the memory component's export.
- **WP3 Measurements M1-M3** (section 7) in the scratchpad, results to
  `research/notes/system2_measure.md`, with the orchestrator's steering probes (`scratchpad/steer/
  probe.py`, `probe_tools2.py`) and their numbers recorded there.

### Wave 2 (the two selves)

- **WP4a System 1 session.** `brain/responder.py` (`anticipate`, `withdraw`, `mind`, `inject`,
  `steer`, `ExchangeRecorded` at generation end), `responder_session.py` (`interrupt()` and a drain to the
  aborted `ResultMessage` before the next query, the path barge-in already uses; drops thinking
  deltas), `early_reply.py` (from `exp/sonnet-solo`,
  with `words` and `covers`), `jarvis_tools.py` (`hold`, `on_action`, `started_by="quick"`,
  `start_task`'s closing sentence, `task_status` over System 1's tasks), `context_assembler.py`
  (thoughts from `ThoughtPort`, side notes merged into one line, `[Task]` lines of System 1's
  tasks), `workers/worker_pool.py` (`all()`, `started_by` on the record), `brain.py`,
  `body_facts.py`, `sdk/client_factory.py` (display unset for every role; role `reflect` with its
  tools and hooks), `sdk/sdk_session.py` (`ToolStarted`), `sdk/rolling_handover.py` (moved from
  `voice/`), `contracts/records/thinking_paragraph.py` and `contracts/ports/voice_port.py`
  (deleted).
- **WP4b Voice.** `voice/voice.py` becomes `Voice.speak` (reader, humour tags, one clause per
  sentence, first-word timing log); the deletions of section 6 under `voice/` and `tests/voice/`;
  `config/voice_config.py` deleted.
- **WP4c Turns.** `turns/commit_sequence.py` (on a steer, the playing clause finishes and the
  unplayed clauses drop), `reply_runner.py`, `utterance_tracker.py`,
  `turn_controller.py` (routing of `ThoughtPassed` by state, worker proposals for System 1's
  tasks as injections),
  `interjection.py` (`Responder.inject`, `ReplyReader`, a turn only when something was said,
  `repair` mode, `ThoughtResolved`), `proposal_gate.py` and `proposal_queue.py` (injection
  proposals), `contracts/records/speech_proposal.py`, the heartbeat's call of `propose_speech`.
- **WP4d Prompts.** `config/prompts/PARADIGM.md` (all of section 3.4, both selves' parts),
  `responder.md` (Quick section 5 with the first-sentence line, the two thought rules, the two
  `<|nothing|>` cases, the humour rule moved in), `voice.md` deleted,
  `tests/personality/test_prompt_phrasing.py` reviewed list.
- **WP5 Reflection component.** `src/jarvis/reflection/`: `room_log.py` (`RoomLog`, append and
  cursor), `reflection_session.py` (Opus session, messages, handover), `reflection_tools.py`
  (`pass_thought` with the grounds rule and the per-pass cap, `start_task`, `tasks`,
  `task_result`, `subscribe`, `recall_deep`), `thought_queue.py` (implements `ThoughtPort`,
  publishes `ThoughtPassed`, writes the store), `task_routing.py` (System 2's and subscribed
  results into passes, the `[Tasks]` tally), `reflection_loop.py` (triggers, dirty flag, fate
  lines from `ThoughtResolved` and `TurnRecorded`), `__init__.py` exporting `Reflector`;
  `config/prompts/reflect.md`.

Contracts between wave-2 packages: WP4c calls WP4a's `anticipate`, `withdraw`, `mind`, `inject`,
`steer`, `generating` and WP4b's `Voice.speak`, and takes second thoughts through `ThoughtPort`;
WP4a reads WP5 only through `ThoughtPort`; WP5 reads the bus (`ExchangeRecorded`, `WorkerEvent`,
`ThoughtResolved`, `TurnRecorded`) and the `TaskPort`.

### Wave 3 (wiring, learning)

- **WP6 Application.** `app/jarvis_app.py` (builds `Reflector`, passes its `ThoughtPort` to the
  brain and the controller, starts and closes it), `app/reload_state.py` (`voice` becomes
  `reflection: HandoverState` with the queued thoughts and subscriptions), `ui/` where it reads
  voice status, `tools/timeline_recorder.py`, and the `JarvisTui._seed_systems()` fix from
  `exp/sonnet-solo`.
- **WP7 Learning (Mirror2).** `lessons/capture_pass.py` (thought lines with their fate, the
  in-context mark per assistant turn, target and outcome labels, `missed`),
  `config/prompts/lessons_capture.md`, `lessons/observation_draft.py`,
  `lessons/lessons_consolidator.py` (scope `reflection`), `reflection/calibration.py` (rules,
  cases, the bar line, counting `declined` and `rejected` as wrong thoughts), the calibration hook
  in `reflection/reflection_session.py`.
- **WP8 Checks.** M4 and M5, then the live integration check: a pseudo-terminal run and marked sdk
  integration tests with log and database evidence for an early-start adoption, a tool sentence,
  a System 1 task told, a pass starting before playback ends, side notes merged in
  `injected_ids`, a second thought interrupting a tool loop, one interrupting text, one starting
  an iteration and one declined, one riding Denis's turn, a System 2 task waking System 2 alone, a subscribed task
  waking both, and a handover of each session forced by config.

## 6. Deleted

`voice/aside.py`, `aside_gate.py`, `floor_clock.py`, `line_drafter.py`, `prompt_rendering.py`,
`voice_session.py`, `voice_style.py` with their tests; `config/prompts/voice.md`;
`config/voice_config.py` and the `voice:` section (its `connection_line` moves to `responder:`);
the `voice` role; `ThinkingParagraph`, the `MindEvent` union and `VoicePort`; `Responder.deliver`;
`SpeechProposal.instruction` and `text`; Quick's first-clause release; the `[Thinking]`,
`[Unspoken]` and voice `[Intent]` lines; `ReloadState.voice`; the summarized thinking display;
`responder.md:123-139` and its "Tell {owner} now:" sentence; `BridgeSource` value
`haiku_speculative`.

## 7. Measurements

- **Steering, settled.** `ClaudeSDKClient.interrupt()` stops a streaming run, whose messages, its
  `ResultMessage` with `terminal_reason` `aborted_streaming` or `aborted_tools` included, drain
  through `receive_response()` before the next `query()` (Agent SDK docs; the barge-in path in
  `sdk/sdk_session.py` uses it today, with a measured drain of 9.5 ms on Haiku). Every second
  thought takes this path. The orchestrator's probes (`scratchpad/steer/probe.py`,
  `probe_tools2.py`) are recorded in `research/notes/system2_measure.md`.
- **M1 System 2 cost and time** (wave 1). Opus medium on messages of 1-3 turns at session contexts
  of 10k, 30k and 60k tokens, cached and after 6 minutes idle, with and without a wiki read; pass
  time p50/p90 and the SDK's usage estimate per hour of talk. The figure informs Denis; the cadence
  stays one pass per System 1 generation.
- **M2 Parallel slowdown on System 1** (wave 1). Haiku medium first text and full answer,
  interleaved n >= 10, alone and with an Opus pass running beside it.
- **M3 Content against wording** (wave 1). 20-30 hand-labelled triples (thought, spoken text,
  Denis's words) through the capture prompt; agreement per target, wording against relevance
  reported separately.
- **M4 The bar** (wave 3). 20 replayed conversations with seeded errors (a wrong figure, a broken
  promise, a misattribution, a privacy slip) and 20 clean ones through System 2: second thoughts
  with grounds, side notes, false second thoughts. Then System 1's judgement: the true and false
  second thoughts injected into Haiku medium with the conversation; the share declined for each.
- **M5 System 1** (wave 3, Quick Q1-Q4). First-sentence length under the prompt line and time to
  first audio; one sentence before a tool; figures kept when telling a worker report; repair form
  on a `[Second thought]`; `<|nothing|>` limited to its two cases.

## 8. Risks

- **Repair comes after the room heard it.** Haiku's known slips (presence lines, privacy, acting
  before knowing) reach speech before System 2 reads them; a privacy slip is heard by the guest
  before any repair. Sonnet for System 1 is one config line; M4's privacy cases show the size.
- **Deference.** System 1 reads a second thought as its own, which invites accepting every one,
  and a passed thought stays passed. M4's second half measures it; the grounds on the line and the
  two `<|nothing|>` cases carry the judgement.
- **Steering mid-answer.** A second thought cuts the running answer after the playing sentence;
  an interrupted tool loop leaves its unfinished step undone, and System 1 redoes it only if the
  repair calls for it. The live check shows how both sound.
- **Spend.** One Opus pass per System 1 generation over a growing cached context, more after idle
  gaps beyond the 5-minute cache. M1 gives the number.
- **Tasks crowd the pool.** System 2's tasks share the two worker slots; `max_tasks_per_conversation`
  caps them, and a System 1 task waits in the queue behind one. System 1 knows its own tasks
  alone, so "what are you checking?" covers those.
- **Telling a report.** Haiku may round or drop a figure from a 150-300-word report (M5).
- **A wrong lesson.** A misattributed speaker turns a guest's remark into a training signal
  (BACKLOG 8b); the capture's owner filter inherits the error.
- **Size of the round.** Wave 2 replaces the speaking path whole; WP8's live check is the evidence
  it holds together.

## 9. Settled with Denis

1. **Spend.** System 2 runs after every System 1 generation, starting before playback ends; cost
   leaves the cadence as it is.
2. **Line names.** `[Second thought]` for the serious level, `[Background thought]` for side notes.
3. **Timing.** A second thought steers at once: it interrupts a running reply (text or tool loop)
   after the playing sentence; it starts the next iteration when nothing runs; it rides with
   Denis's turn while he speaks. Side notes queue, merge and ride with the next turn.
