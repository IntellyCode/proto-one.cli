# Decisions: Turns: drafts, commit, rewind

- System 1 starts at every pause on the whole utterance; its tools wait for the commit (D-448,
  D-563, D-574).
- The session holds his words, the completed actions and the speech he heard (D-570).
- One rewind takes an unheard reply out, and one query path carries every reply (D-573, D-575).

## D-448 System 1 starts at every pause
**Status:** accepted, 2026-11-19, Denis.
**Amended by:** D-563, D-570, D-574.
**Decision:** after `turns.start_silence_s` (0.4 s) of silence System 1 starts on the transcript so
far; no end-of-turn model sits on the path. Claude's first-token time is the pause before Jarvis
speaks. The draft and commit rules are D-563, D-569, D-570; a draft sends the whole utterance
(D-574).
**Why:** `research/notes/r15_voice_latency.md` and `r15_turn_taking_advice.md`; one warm session
drains an interrupted reply in 6 ms, so one session carries the started replies.
**Dropped:** Smart Turn, the end-of-turn judge and its calibration.

## D-475 Jarvis follows the conversation in real time
**Status:** accepted, 2026-11-23, Denis's vision; orchestrator.
**Amended by:** D-563, D-574.
**Decision:** System 1 hears the room as one continuous session, follows what is said as it
happens, acts on an instruction when it is complete and stays quiet until the floor is free. Its
draft, commit and stop rules are D-563, D-569 and D-570; a draft is the whole utterance (D-574).
**Why:** Denis's vision of a companion who follows the conversation.
**Dropped:** sending each pause as a new piece only, and tools running while he speaks (D-563).

## D-491 Tool calls are never held
**Replaced by:** D-563.
Tool calls ran the moment System 1 made them, while the owner talked. A call that acts before the
commit cannot be taken back, so every call waits (D-563).

## D-492 An unheard reply leaves the session by a fork rewound at the owner's onset
**Status:** accepted, 2026-11-26. Amends D-481 and the `[Listening]` line of the listening reply.
**Amends:** D-481.
**Amended by:** D-508, D-573, D-575.

**Decision:** the `responder` role persists its session transcript: its options carry neither
`--no-session-persistence` nor `CLAUDE_CODE_SKIP_PROMPT_HISTORY`; every other role keeps both.
`SdkSession.point` holds the session id and uuid of the latest main-thread assistant message, and
`SdkSession.tasks` the tasks the CLI process runs. Each query records its framed text (`sent`) and
the session's point when it started (`anchor`) on its `Reply`. `Responder` reads `SpeechStarted`
on its own bus subscription. At an onset, while a listening reply has sent its query, released no
unit, run no tool call, and writes or holds speech, and the live session runs no background task,
`SessionFork` (`brain/session_fork.py`) opens **(the class left with D-573: `Anchor` holds the point
and the fork)** `ResponderSession.fork(anchor)`: the same settings
with `resume`, `resume_session_at` and `fork_session=True`, beside the live session. A piece that
supersedes the reply (one of the first `turns.interrupt_sentences` sentences, or the
`turns.queue_sentences` flush) takes the open fork: the reply is cut, the fork becomes the live
session under the same job id, the old session closes in the background, and the piece's query
repeats the reply's `sent` text ahead of the piece's speech, with no `[Listening]` line for that
reply. The turn-context `[Said aloud]` ids of the reply's query return to the session prompt's
pending set. A fork still opening at the piece is discarded and the piece takes the `[Listening]`
path; a fork is discarded when its reply is released, when an injection or turn query clears the
reply, and at rotation. A released reply, played in part or not at all, keeps the `[Said aloud]`
fact path. Each fork logs at INFO its onset and rewind uuid, its time to ready, its use with the
switch time, and its discard with the reason and age.

**Why:** the owner's speech supersedes most unheard replies, and a session that never held the
reply answers his words alone. Measured (`research/notes/r12_rewind.md`, `r12_onset.md`, and the
addendum there): the fork is ready in 0.33-0.39 s, inside the 0.46 s minimum from onset to piece;
the switch takes 0.01 s; 2% of onsets with a reply present bring no piece.

## D-501 The sentence count belongs to the floor; queued pieces wait for a boundary
**Replaced by:** D-563.
A sentence count queued his pieces while a reply ran. The queue kept words waiting and resolved them
with an older reply's outcome (D-563).

## D-540 Drafts grow to a unit of three sentences, then anchor
**Replaced by:** D-563, D-573.
A submission under three sentences was a draft, and longer ones were kept and queued. Every
submission is a draft of the whole utterance (D-563).

## D-563 Every submission is a draft of the whole utterance; tool calls wait for the commit
**Status:** accepted, 2026-12-16; Part C of the reflex round 2 plan; Denis's live test is pending.
Supersedes D-540 where it keeps a submission at `turns.unit_sentences` and queues later pieces
(`turns.unit_sentences`, `turns.queue_sentences`, `Reply.tail`, `Reply.acted`, the `_queued` list
with its joins at a tool call, at the reply's text, at the reply's end, at the playback and at the
commit, `ResponderSession.append`, `on_text`); keeps D-540's draft, anchor and `[Listening]`
definitions. Amends D-558 (a held line's notice carries the line's first words; every speak line's
text is logged with its id) and D-560 (the reflex judges the whole utterance).
**Replaces:** D-491, D-501, D-540.
**Amends:** D-448, D-475, D-509, D-558, D-560.
**Amended by:** D-569, D-570, D-573, D-574, D-575, D-581.

**Decision:** Every submission of the owner's words before the commit is a draft. A piece cuts the
draft that writes and takes the fork of the session rewound to the anchor, the end of the last
committed turn; the fork's first message holds the whole utterance since the anchor, so the session
receives an utterance of any number of pieces as one message. `Reply.since` holds the whole
utterance so far and the reflex judges it. `Responder._rewinds` holds while the reply is listening,
streaming, anchored, unreleased and unplayed. A tool call of System 1 other than `speak` and
`ToolSearch` waits at a `PreToolUse` hook (`CommitGateHook`, installed by `ClientFactory` for the
responder through `gate`) for the verdict of its reply: `Reply.decide(True)` when `mind()` releases
the reply, `decide(False)` when a later piece or a cut replaces it; the hook answers `{}` on True
and a deny with the reason "The owner kept talking; this turn was replaced." on False. A reply that
starts `live` (a typed turn, an injection) is decided True. A decided reply keeps its verdict
through `yield_floor`: a tool call after the commit runs. The hook's matcher timeout is
`COMMIT_WAIT_S` (600 s). After the commit, speech over a released reply takes the `yield_floor`
path: the opener and every line that played or stopped reach the session as notices, the owner's
words before them, the opener, and his words after them arrive in spoken order. **(a stop keeps what
happened; `yield_floor` and the notices left with D-570)** The notice of a held line reads **(left
with D-570)** `Speech S3 held, it began "<first eight words>": you chose to hear Denis out first;
repeat S3 when it still fits`. `ResponderSession` logs `Speech text: session= line= text=` at DEBUG
when a call completes and when an opener is injected, and `Speech text: session= line= cut text=`
when a query ends with a speak call still being written. A piece that supersedes a draft that never
reached the session (its query still waiting for the lock or the connection) sends the whole
utterance since the draft (`Reply.since`) in its own query, and `[Listening]` follows only a draft
that had started to write. **(`[Listening]` left with D-573, the earlier drafts' words with D-574)**
A superseded draft's reflex opener line that never played leaves the ledger with no held notice.

**Why:** D-540's reasons, weighed. (1) Pieces queued against a finished reply waited for the bound
or the commit (up to 32 s after a `<|nothing|>` reply, log 2026-11-30 16:30-16:31) and a queued
piece resolved with an older reply's outcome: the queue leaves, so the wait and the stale outcome
leave with it. (2) Drafts give a ready reply at every pause: every submission is a draft and every
pause keeps its ready reply. (3) Anchors keep three sentences of owner context out of the rewind:
the fork reopens at 0.34 s plus 0.1 to 0.7 s on the first token, paid while the owner still speaks
(`research/notes/r12_rewind.md`), and resending the whole utterance at each pause sent 11,652 to
30,840 words over the owner's five longest monologues (36 to 53 pauses each), about 15k to 41k
uncached tokens on the subscription; Denis accepts that cost for a reply that answers the whole
utterance. (4) The queue kept System 1 silent while words waited: speech plays only from the commit
and draft lines open `held`, so System 1 is silent in the same way. The keep path ran tool calls
during the owner's speech (D-483); a tool call that acts in the world before the commit cannot be
taken back, and a held call can, so every call waits (`research/notes/held_lines_study.md`: a
187-word utterance on 2026-12-11 left twelve held lines in one turn, six dropped at fork switches).
The notice of a held line carried the id only, and the speak lines' text left no record in the log.

**Assumptions:** The 600 s hook timeout is an assumption: the wait ends at the next pause or the
commit, and a 75 s wait passed in a live check (`tests/sdk/test_live_commit_gate.py` pins hold and
deny against the CLI). The notice names eight words (`HELD_WORDS`), an assumption Denis tunes.
`ClientFactory` hands the commit gate to `ChromeHook`, whose call waits for the gate first and runs
`ready()` (which opens Chrome) only for a call the gate passes; PreToolUse hooks run beside each
other, so the order lives in one hook. A browser call held at the gate opens nothing, and a denied
one never opens Chrome. A reply that reaches a tool call first, with no speech waiting, still
commits at the floor and `UtteranceTracker.advance` still interrupts a committed reply with no
speech waiting; System 1's first call is `speak` by its prompt.

## D-569 New words stop a committed reply at its next step boundary; the anchor moves with each completed step
**Status:** accepted, 2026-12-17; the interrupt-after-commit plan
(`plans/r16_interrupt_after_commit.md`, orchestrator amendments 1 to 3). Amends D-563 (a decided
reply keeps its verdict through `yield_floor`; the anchor is the end of the last committed turn) and
D-540 (a piece that arrives over a running reply). Numbered after D-568; renumber at merge when
another branch took it.
**Amends:** D-563.
**Amended by:** D-570, D-575.

**Decision:** The owner's words reach System 1 after the last completed step of the committed reply:
a completed step stays in the session, an unfinished one stops, and the session's rewind point is
always the end of the last completed step. The owner's sequence: sentence 1, interrupt, rewind;
sentence 2, interrupt, rewind; sentence 3 commits; tool 1 runs and finishes; tool 2 starts; sentence
4 interrupts (tool 2 finishes first when it executes, and stops at once when it is being written or
held); the new reply anchors after the last completed step; sentence 5 interrupts that draft and
forks at the same point.
`Responder._cut` interrupts a reply whose verdict is True **(a barge-in stops it, D-570)** through
`ResponderSession.interrupt_after_step(turns.step_wait_s)`, which waits for the open tool calls to
answer and then interrupts; every other reply and `close()` interrupt at once. `_deliver` cuts every
running reply (a `live` committed reply included, which covers typed text over a running tool).
`_rewinds` requires `not committed`: a committed reply never opens or takes a fork. `mind()` calls
`ResponderSession.keep_turn()` at the commit, so a committed reply that completed no step still
keeps its message in the anchor. `SdkSession.point` is the end of the latest completed step: a
main-thread assistant message with no tool call and some block beyond thinking, or the tool-result
message that answers the last open call the session saw issued, skipping the injected opener call;
messages read after `interrupt()` or `abort()` leave it; `keep_prompt()` moves it to the latest
prompt echo while no step followed the echo. A typed piece is a committed turn: its reply starts
decided True, so its tool calls pass the gate, and it interrupts the running reply at the step
boundary as a voice piece does. The reply to any piece after the commit is a draft under D-563.
`turns.step_wait_s` is 60.0.

**Measurements** (haiku, `ClaudeGateway.open`, probes of the plan;
`tests/sdk/test_live_interrupt_steps.py` pins them): a complete executed call records
`assistant[tool_use]`, `user[tool_result]` and the stream's `UserMessage.uuid` equals the transcript
entry's uuid; an interrupt while an in-process tool executes cancels the handler (`CancelledError`
15 ms later) and the transcript holds the call, a rejected result "The user doesn't want to proceed
with this tool use" and the marker `[Request interrupted by user for tool use]`; a call held at the
gate is cancelled by the interrupt and its handler never runs; an interrupt between steps keeps call
1 with its real result and rejects call 2; a call still being written leaves nothing in the
transcript (`research/notes/speak_study_interrupt.md`); a fork resumed at a tool-result uuid keeps
the result, and one resumed at the `tool_use` message reports it missing; with `replay=True` the
prompt echo carries the uuid of the transcript's prompt entry.

**Assumptions:** A1 the owner's trigger "sentence 4 arrives" is a piece sent at a pause. A2 a
committed reply's call executes from its `ToolCall` event. A3 `speak` and `ToolSearch` finish well
under a second, so the wait ignores `speak`. A4 a built-in tool (Bash, WebFetch) killed by the
interrupt behaves as the in-process tool (unverified). A5 `turns.step_wait_s` of 60 s is a guard
Denis tunes; a longer tool is cancelled and recorded as rejected. A6 the stream carries no
tool-result echo of the opener's injected call, or one whose id the session skips (unverified; the
live file runs no opener). A7 a committed reply with no assistant message and no tool result when
the interrupt lands has its prompt echo in the stream (`replay=True`). A8 `[Listening]` keeps its
meaning after a step interrupt; the transcript's marker and rejected result carry the stopped call.

## D-570 The session holds exactly what happened in the world
**Status:** accepted, 2026-12-17; the one-rule plan (`plans/r16_one_rule_turns.md`). Supersedes the
held, cut, notice and `repeat` parts of D-558 (`held` and `cut` statuses, `SpeechNotice`, `Room`,
`SpeechAbandoned`, the `repeat` field of `speak`), the post-commit parts of D-563 (a released reply
that yields the floor and runs on) and the pause-triggered interrupt of D-569, keeping D-569's
moving point and `turns.step_wait_s`. Numbered after D-569; renumber at merge when another branch
took it.
**Amends:** D-448, D-558, D-563, D-569.
**Amended by:** D-573, D-575, D-578, D-579, D-583.

**Denis, 2026-12-17:** "We should have one clear system. We no longer should have any queuing. ...
if you committed and I start speaking, you rewind immediately as soon as my new words come in. You
don't wait for me to finish to rewind because otherwise that gives him time to do stuff." "A tool
call that run can't be rewound. Generated text can (ah we have the speak tool now! ... Yes the speak
tool should be rewound...)". "Yes barge in is the right thing here. That is a separate system and
should be reused rather than a new mechanism for this."

**Decision:** System 1's session holds the owner's words, the actions that completed and the speech
he heard. A barge-in (voice, key, speech before the answer's audio, addressed typed text) calls
`Responder.stop(cut)` through `ReplyRunner.stop()`. **(every typed line, D-578; `ReplyTask`,
D-576)** A draft is cut at once and rewinds at its next piece (D-563). **(a reply nothing came of
leaves at the stop, D-573, D-575; a sound holds before a word stops, D-579)** A committed reply
marks the lines the cut shows played, lets the executing tool call answer (at most
`turns.step_wait_s`; a call not yet started never executes), is interrupted, and the conversation
continues on a fork resumed at `ResponderSession.kept_point(played)`: the latest of
`SdkSession.steps` that answered a call other than `speak` or whose answered `speak` calls all
played in full (whichever step is later), the prompt echo when none qualifies. The speech lines
after the point leave the ledger; the reply's `[Said aloud]` line holds the words the room heard;
the next draft chain anchors at the point. A fork that fails to open leaves the session as it is and
opens the next message with `[Listening]`. The owner's sequence: sentence 1 and 2 rewind; sentence 3
commits; tool 1 finishes; tool 2 starts; sentence 4 stops it, the session keeps sentence 3 and tool
1, sentence 4 goes in after them; sentence 5 before any action is a draft rewound to that point.

**Removed:** `SpeechNotice`, `Room`, `SpeechAbandoned`, `SpeechLine.repeat_of/spoken/reported`, the
statuses `held` and `cut`, `SpeechLedger.held/cut/deviations/text`, the `repeat` field of `speak`,
`Responder.yield_floor/interrupt`, `ResponderSession.keep_turn`, `CommitSequence.tool_text`,
`ResponderPort.tool_running`, `YIELDED`.

**Assumptions:** A fork at a step boundary that precedes answered `speak` calls removes those calls
(`tests/sdk/test_live_interrupt_steps.py` pins it); speak lines play in the order of their calls; an
opener's injected call counts among the calls answered at every step, so an unplayed opener leaves
only the prompt echo to keep; `Responder.stop` closes the reply's tool gate and returns, and a
responder task waits for the executing call (up to `turns.step_wait_s`), interrupts and rewinds; the
turn controller goes on meanwhile and every query of the responder waits for that task.

**Orchestrator's resolution, 2026-12-17 (verification of a59b7ac):** Denis ranks "a tool call that
ran can't be rewound" above the rewind of unheard speech. The kept point is the latest step that
completed a non-`speak` call or whose `speak` calls all played, whichever is later; a `speak` line
before a kept action stays in the session and the next `[Said aloud]` record states what the owner
heard of it. A stop of a committed reply that has not reached its stream cancels it and sends no
query. At a stop the reply's tool gate closes: every later `PreToolUse` check of that reply denies,
and the wait covers only calls that passed the gate. The controller is not held during the wait.

## D-573 A reply the owner did not hear leaves by one rewind
**Status:** accepted, 2026-12-28; Denis's live test is pending. Keeps D-570's rule and kept point.
**Replaces:** D-540.
**Amends:** D-492, D-508, D-558, D-563, D-570.
**Amended by:** D-574, D-575.

**Decision:** There is one way out for a reply the owner did not hear: the session is rewound to
the point before it, then asked. `Anchor` (`brain/anchor.py`) alone holds that point, which belongs
to the conversation, the waiting fork and the words his next draft repeats. **(a draft is the whole
utterance, so no words are held for it, D-574)** `expect_more()`, called
by the turn controller when he speaks again during a draft, opens the fork early and cuts nothing.
The next draft rewinds a draft that has sent its query. `drop_draft()` (stop key at a pause,
`drop_utterance`, mute, silent close) takes the draft and its words out of the session, and its
notices keep waiting. `drop_injection` uses the same rewind. **(left with D-575)** A fork that fails
is tried once more;
then, as with no point ahead of the session's first query, a fresh session opens from the
conversation's lines. A draft's words join those lines when its turn commits.

**Replaces:** in D-558, the `[Listening]` head of the next message and the `[Listening]` line of a
superseded reply; in D-563, the `[Listening]` definition kept from D-540 and `Responder._rewinds`
with its played and released conditions; in D-570, "a draft is cut at once and rewinds at its next
piece" for dropped words, and "a fork that fails to open leaves the session as it is and opens the
next message with `[Listening]`". D-492's `SpeechStarted` subscription and `SessionFork` leave.

**Why:** 180 of 947 replaced drafts since 18.12.2026 had no fork ready and kept sentences he never
heard. The fork was opened by the responder's own reading of the speech onset, which arrived once:
before the query was sent, or ahead of the draft it belonged to, it opened nothing.

**Assumptions:** The rewind that opens its own fork costs the fork's connect time (0.33 to 0.39 s,
D-492), paid where no onset preceded the piece.

## D-574 A draft is the whole utterance, and a joke is spoken untagged
**Status:** accepted, 2026-12-28; Denis's live test is pending.
**Amends:** D-067, D-448, D-475, D-477, D-563, D-573.
**Amended by:** D-575.

**Decision:** His words travel as `Line(text, typed, unsure)`. At each pause that adds words the
turn side builds one `Line` **(a changed word sends a draft too, D-575)** from the whole final
transcript, and the draft sends it on the session
rewound to the anchor, so System 1 reads an utterance once, in the recogniser's latest form. The
commit records the whole final. `unsure`, the words below `audio.unsure_confidence`, gives the
`[Hearing]` line of drafts and typed turns. Held speech answered in one query is a list of lines,
one speech line each. Words of a committed turn cancelled before its query go ahead of the next
draft's line. A replaced draft leaves no lines in the recorded exchange. A reload keeps the
requesting turn's text from the turn log.

The prompt keeps every sentence about when a joke fits and which kind; `ReplyReader` strips a
`⟨h:…⟩` tag that an older session or memory holds. The `humour_attempts` table and its rows stay
until the database step. `SpokenReply` reads System 1's sentences with `ReplyReader` itself.

**Replaces:** in D-563, the message that carries each earlier draft's words ahead of the new ones;
in D-573, "the words his next draft repeats", which `Anchor` held; in D-448, the piece of new
words as the unit sent at a pause; `Heard`, `HeardRun`, `IdentityBand`, `SpeakerRuns`,
`HearingNotes` and `ReloadState.requester_heard`; the humour tag of the responder prompt with
`HumourType`, the `humour_attempts` writes, `Voice`, `ClauseSpeakerPort` and the `Reply` record.

**Why:** In 38% of repeated pauses the recogniser had improved earlier words; the turn log got the
better version and System 1 kept the first. `[Hearing]` missed spoken turns, because the final it
read was published at the commit, after the draft was sent. Every voice is the owner's, so runs
of speakers carried one person. The humour tags had no reader.

## D-575 One query path, and the conversation's lines join when the reply is over
**Status:** accepted, 2026-12-29; Denis's live test is pending. Keeps D-570's kept point.
**Amends:** D-492, D-558, D-563, D-569, D-570, D-572, D-573, D-574.
**Amended by:** D-576, D-577, D-579.

**Decision:** Every query of System 1 (draft, typed or held turn, turn about the notices) is a
`Generation` run by one task of the responder; its listener reads a queue and going away cancels
nothing. `Responder.answer` starts or releases it, and `ended(played_ids)` or `stop(cut)` finishes
it. **(`ReplyTask` calls them, each naming the reply, D-576, D-579)** When the reply is over, its
told notices, his words and what was said aloud join the
conversation's lines in that order. **(`[Said aloud]` reaches System 1 only where its session cannot
know, D-577)** A reply stopped before any sound or finished action leaves the
session, whatever its kind, and the next query carries its notices, catch-up lines and committed
words once. A notice is told when its reply runs to its end, or is stopped after its first sound.
A new draft is sent when its words, compared by letters and digits, differ from the draft's.
`Conversation` holds the session, the rewind, the handover and the lines.

**Replaces:** in D-570, "a draft is cut at once and rewinds at its next piece" for replies nothing
came of, which now leave the session at the stop; in D-572, "told when the turn that carried it
commits" and Claude's receipt as the condition: a notice of a finished action with no sound keeps
waiting; in D-573, `drop_injection` and "the words his next draft repeats"; in D-574, "at each
pause that adds words" (a changed word sends a draft) and "words of a committed turn cancelled
before its query go ahead of the next draft's line": they go ahead of the next query's lines.

**Why:** Three query paths each kept their own account of what the session and the lines held, so
words and news were lost or carried twice when a reply was cut, failed or overtaken.

**Assumptions:** 16 of 1,368 repeated pauses change a word and add none; each costs one rewind.
A handover that installs while a reply is open gets that reply's lines with its next message.
