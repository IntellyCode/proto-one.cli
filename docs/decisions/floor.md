# Decisions: The floor: who speaks, stops and typed lines

- A sound holds a reply and its next tool call; a word takes the floor (D-579, D-581).
- A typed line stops Jarvis and ends the owner's turn (D-578, D-579).
- One `ReplyTask` holds each reply from the call of System 1 to its record (D-576).

## D-098 Typed in, typed out
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-578.
**Decision:** `SpeechRouter.say` is the one show-or-speak switch: a typed turn is answered on
screen, a spoken turn through TTS. A line typed while the owner speaks or pauses joins his turn,
and that reply is spoken (D-578).
**Why:** the answer matches the keyboard or the voice that carried the turn.
**Dropped:** a second reply path for typed turns, and showing and speaking at once (he types in
quiet places).

## D-576 One reply task holds each of Jarvis's replies
**Status:** accepted, 2026-12-29.
**Amends:** D-500, D-575.

**Decision:** `turns/reply_task.py`, `ReplyTask`, is one reply of any origin (a committed draft,
typed or held lines, the notices) from the call of `Responder.answer` to its record. The controller
holds the current one and decides the floor. `reply_id`, made with the task, is the utterance id
given to `say()`, the `reply_id` of `ToolCalled` and `ToolAnswered`, and the `utterance_id` of the
assistant row. `ReplyTask` alone says the usage and connection lines and records them. `Notices`
owns `due` and `postpone`. `AudioPlayer` starts a clause id afresh at `label`, so a failure line
sounds under the reply's id. The turn table in `docs/ai/turns.md` is the specification.

**Replaces:** `CommitSequence`, `Interjection`, `SpokenReply`, `ReplyRunner`, `Interruption` and
`turns/answer_queue.py`; `TurnStateMachine.unanswered`. The usage line now joins the recorded
reply for a typed or spoken turn. A typed or held line that fails to be written is logged and
answered.

**Why:** Five classes each held a part of one reply, and a stop between the commit and the call of
System 1 lost the owner's words.

## D-577 `[Said aloud]` reaches System 1 only where its session cannot know
**Status:** accepted, 2026-12-29; Denis's live test is pending.
**Amends:** D-558, D-575.
**Amended by:** D-579.

**Decision:** System 1's session holds its `speak` calls, answered `queued`, and reads them as
heard. The next message carries `[Said aloud]` with what he heard for a cut reply, for a speak
line kept only for a later action, and for a reply the voice failed on; `(nothing)` stands for
none of it. Words the session never held reach it through the conversation's lines, in the next
session prompt or catch-up head: the usage and connection lines, and a reply that ends after a
handover. The conversation's lines and `ExchangeRecorded` keep one `[Said aloud]` line per reply.

**Replaces:** in D-442 and D-207, the `[Said aloud]` line of every earlier assistant turn the
session lacks, read from the turn log; in D-575, the words said aloud of each completed reply in
System 1's next message.

**Why:** Each completed reply reached System 1 twice, as its own `speak` calls and as a line.

**Assumptions:** A spent-usage line is said when no sentence of the reply arrived and, for a turn
about the notices, the query before succeeded; `Responder` reads the rule `ReplyTask` speaks by.
**(`failure_line` answers it, D-579)**
What he heard of a reply the voice failed on midway is unknown and reads as `(nothing)`.

## D-578 A typed line stops Jarvis, and a reply waits while he speaks
**Status:** accepted, 2026-12-29 (the typed line: Denis, 2026-12-28); his live test is pending.
Amends D-542 and D-570.
**Amends:** D-098, D-458, D-495, D-503, D-542, D-570.
**Amended by:** D-579.

**Decision:** Every typed line stops Jarvis while he speaks or prepares an answer, as the owner's
voice does. A line typed while the owner speaks or pauses, or during a sound of his that awaits
its verdict, waits for his spoken turn: one query holds his words and the lines, in that order,
in place of the draft, and the reply is spoken. **(in a pause the line is answered at once with his
words; with no words said it is answered alone, D-579)** While a sound of his awaits its verdict in
a
speaking state, speech output holds its next clause (`SpeechOutputPort.hold`); **(and the next tool
call, D-581)** words take the
floor, a wordless sound lets the reply sound, and a sound of `turns.silent_close_s` with no words
counts as wordless.

**Replaces:** in D-542, "`NameGate` asks it for every muted name and for every typed line during a
reply": the classifier judges muted names alone. In D-570, "addressed typed text" among the
barge-ins: every typed line. The hold of speech and typed lines for the reply after
(`QueuedSpeech`) leaves: with the sound held, no reply plays while a sound of his is undecided.

**Why:** A line typed while he spoke to Jarvis started a reply at once and left his sentence for
the next query; a reply that began to sound as he finished a sentence turned echo listening on,
which abandons the open utterance, and the sentence was lost.

**Assumptions:** `silent_close_s` is longer than any run of words without a partial transcript.

**The screen (same date).** One `Transcript` (`ui/transcript.py`) holds the conversation; the
brain view draws it and the line screen prints its finished turns. An event with an id updates
that entry and a record replaces its words, so a typed reply takes the way of a spoken one and
the `write` callback to the terminal leaves. `TurnWithdrawn.dropped` tells dropped words, which
leave the screen, from words he goes on from, which stay; `UserTextSubmitted.utterance_id` names
a typed line on the screen and in its record.

## D-579 A sound holds a reply, a word takes the floor, and a typed line ends his turn
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-570, D-575, D-577 and
D-578.
**Amends:** D-570, D-575, D-577, D-578.
**Amended by:** D-581.

**Decision:** Whatever a reply is while nothing of it plays (committed and silent, about the
notices, in a gap, being written), a sound of the owner's holds its sound, the first word stops it,
and a sound without words lets it go on. A typed line stops a reply and ends his turn: with words
said it is answered with them, at once in a pause and at the next pause while he speaks; with none
it is answered at once, and the sound goes on to the guard. A sound under way counts as wordless
once it has run `audio.stt_chunk_s`. `ended` and `stop` name the reply; a reply whose audio played
whole ends when the next is asked. `ResponderPort.failure_line(error)` gives and records the usage
or connection line. A voice that fails after words sounded keeps them, recorded with the cut mark,
and the next message says them.

The screen holds one object per turn of his and per reply, in the order they began; views flatten
them into entries. A typed line stands below the sentence he is speaking, an utterance that closes
unanswered leaves the screen (`TurnWithdrawn`, dropped), a record without words draws nothing, and
both screens subscribe to `Transcript.EVENTS`.

**Replaces:** in D-570, speech before the first sound of a commit, and speech before the first sound
of news, taking the floor at its onset; in D-577, the usage line said by the responder's own copy of
the rule, and a reply the voice failed on midway reading as `(nothing)`; in D-578, a typed line
waiting for the spoken turn's commit.

**Why:** A cough between the commit and the first sound cost him the answer; a line typed after a
cough, after words for someone else or during a thinking draft waited up to `silent_close_s`.

**Assumptions:** The first partial of a sentence arrives within `audio.stt_chunk_s` of its onset. A
tool of the reply may start between the first sound and the first word.

## D-581 A sound holds the reply's next tool call
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-579.
**Amends:** D-563, D-579.

**Decision:** The sound that holds a reply's sound also holds the reply's next tool call.
`TurnController._hold` calls `Responder.hold` beside `SpeechOutputPort.hold`, at the same points.
A tool call of the running reply waits in `Responder._cleared` until the hold ends and the turn
commits; then it runs when the reply is not cut, and words that stop the reply deny it. A tool call
already running finishes and keeps its result. `speak` and `ToolSearch` pass at once. Every release
of the speech output releases the hold: the verdict, mute, a stop, a silent close, the end of the
controller's run and `Responder.close()`.

**Replaces:** in D-579, "In that time, about 0.7 s, System 1 may still start a new tool."

**Why:** A tool call started during the sound acted before his words reached the reply, and the
stop came too late to undo it.

**Assumptions:** The guard's verdict ends a wordless sound within `turns.silent_close_s`, and the
first words of a sound arrive within `audio.stt_chunk_s`. Both are unmeasured on his microphone.
