# turns: who holds the floor

**Owns.** The turn layer between hearing and System 1. One spoken turn reads in three files:
`TurnController` (who has the floor), `UtteranceTracker` (his words: pauses, drafts, the commit)
and `ReplyTask` (Jarvis's answer, from the call of System 1 to its record). Beside them:
`TurnStateMachine`, `BackchannelGuard`, `HalfDuplex`, `Notices`, `TurnRecorder`,
`ConversationClock`, `line_of`.

**Contract.** In: `SpeechInput` events and transcript reads, typed lines, `StopRequested`,
`VoiceBargeIn`, `Notice`. Out: calls on `ResponderPort` and `SpeechOutputPort`; `TurnRecorded`,
`TurnStateChanged`, `TurnProvisional`, `QueueNoted`, `NoticeTold` on the bus.

**One reply (D-576).** `ReplyTask` is made with what it answers: a committed draft and its
transcript, typed lines, or nothing (the turn about the notices). Construction calls
`Responder.answer`, so from the commit on his words belong to a reply that a stop can end. Its
`reply_id` is the `utterance_id` of every clause (`ClauseStarted`, `PlaybackChanged`), of the tool
events (`reply_id`) and of the assistant row. It speaks the sentences while the user turns are
written (a failed write is logged), says the usage or connection line, writes the assistant row and
puts turns answered `<|nothing|>` off the record. The row's `source` is `system1`, `interjection`
or `agent_report`; its `text` is the whole heard reply; `opener_text` is the opener as heard.
The controller holds the current one in `_reply`.

## The table of the turn

`tests/turns/test_turn_table.py` pins every cell through `TurnController` (echo cancellation on).
"Stop" silences speech and calls `Responder.stop`; "floor" means the reply is stopped and the state
is `user_speaking`; a dash leaves everything as it is. A reply has the state `answer_speaking`, the
turn about the notices `interjecting`.

His voice:

| State \ event | speech start | first word | a wordless sound | voice over playback |
|---|---|---|---|---|
| `idle` | speaking | speaking | paused | speaking |
| he speaks (`user_speaking`) | - | - | paused | - |
| a draft waits (`user_paused`) | speaking, `expect_more` | speaking, `expect_more` | paused, `expect_more` | speaking, `expect_more` |
| draft of nothing (`user_thinking`) | speaking, `expect_more` | speaking, `expect_more` | thinking, `expect_more` | speaking, `expect_more` |
| reply without sound | floor (resume) | floor | paused: his turn goes on | floor |
| reply plays | backchannel guard | guard | guard | floor, cut noted |
| gap in a reply | guard, sound held | floor, cut noted | guard drops it | guard, sound held |
| news without sound | floor | floor | paused | floor |
| news plays | guard | guard | guard | floor, cut noted |

Keyboard and time:

| State \ event | typed line | stop key | time passes | news at a tick |
|---|---|---|---|---|
| `idle` | answered | `Responder.stop` | - | turn about it |
| he speaks | waits for the spoken turn | `Responder.stop` | - | waits |
| a draft waits | waits for the spoken turn | draft dropped, idle | commit, answered | waits |
| draft of nothing | waits for the spoken turn | draft dropped, idle | silent close: commit, answered, idle | waits |
| reply without sound | stopped, line answered | stopped, idle | reply ends, idle | waits |
| reply plays or gaps | stopped, line answered | stopped, idle | reply ends, idle | waits |
| news without sound | stopped, line answered | stopped, idle, news put off | ends, idle | waits |
| news plays | stopped, line answered | stopped, idle | ends, idle | waits |

**Typed lines.** A line that waits joins his spoken turn: the commit sends one query of his words
and the lines, in that order, in place of the draft, and the reply is spoken. A turn that ends
with no commit leaves the lines to be answered at the next idle tick. A line typed during a sound
of his that awaits its verdict stops the reply and waits for the verdict.

**A reply waits while he speaks.** While the guard runs in a speaking state, the controller holds
speech output (`hold(True)`): a silent reply and a gap ahead of the next clause stay silent, and
`is_playing()` reads False. Words take the floor at their first partial; a wordless sound is
abandoned and the reply sounds. A sound that reaches `turns.silent_close_s` with no words counts
as wordless, and the owner's mute clears the guard. This covers the reply of a typed line and of a
tool commit; a voice commit with speech waiting and the news take the floor at the speech start.

**News (D-572).** `Notices` alone knows whether a notice was told, and when Jarvis raises news by
himself: `due` and `postpone` (`turns.notices.RETRY_S`, 60 s, assumed). A notice is told when its
reply runs to its end, or is stopped after its first sound (D-575). His words over the turn before
its first sound stop it: `Responder.stop` rewinds its query and the notices ride with his words.
A failed query is said once. Muted, notices are spoken; off the record, their turn is recorded so.

**The one rule (D-563, D-569, D-570).** After `turns.start_silence_s` (0.4 s) of silence System 1
starts on the whole utterance as a draft. Speech that resumes in the pause calls
`Responder.expect_more` (a cough keeps the draft); changed words rewind it. Dropped words (the stop
key at a pause, `drop_utterance`, mute, a silent close) call `Responder.drop_draft`. The turn
commits once a sentence or a tool call waits and the silence reaches `turns.commit_silence_s`.
After the commit, new words stop the reply at its next step boundary: completed actions stay,
unheard speech leaves.

**The resume window.** A voice commit whose draft has speech waiting is `ReplyTask.unanswered`
until its first audio. Speech starting then takes the committed turn back.

**Example.** "Book the lab... for Thursday." The pause sends "Book the lab" as a draft; "for
Thursday" arrives and the whole utterance goes again; 1.0 s of silence commits; the reminder tool
runs; "no, Friday" over the confirmation stops it, the completed call stays in the session, and
"no, Friday" goes in after it.

**Decisions in force.** D-448 start at every pause; D-572 news is told once; D-469 a voice over
Jarvis stops him; D-501 the sentence count belongs to the floor; D-533 conversation lifetime;
D-540 drafts (amended by D-563); D-556 the final pass leads at a pause; D-560 the reflex plays
first at the commit; D-563, D-569, D-570 the one rule; D-573 one rewind; D-574 a draft is the whole
utterance; D-575 one query path; D-576 one reply task.

**Mistakes made here.** Muting on any silent reply (round 7): silence in passing is normal; mute
is the model's act. Held-line notices, `repeat` and the quiet-room check (D-558 parts) were built
and removed by D-570: one system, no queue.

**Open.** A smarter end of turn than the fixed commit floor (parked). The barge-in key cuts no
reply that has not reached its stream (pre-existing, noted 12-17).

**Tests.** `tests/scenarios/` (`test_reply.py`, `test_news.py`, `test_interruption.py`);
`tests/turns/` (`fakes.py` holds `drain()`); text-mode runs
(`research/notes/r16_turns_textmode.md`); evidence: `turn_taking.md`, `turn_taking_v2.md`,
`r15_turn_taking_advice.md`, `r16_turns_grep_cancel.md`, `r12_onset.md`, `r12_rewind.md`.
