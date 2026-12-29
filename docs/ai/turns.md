# turns: who holds the floor

**Owns.** The turn layer between hearing and System 1. One spoken turn reads in three files:
`TurnController` (who has the floor), `UtteranceTracker` (his words: pauses, drafts, the commit)
and `ReplyTask` (Jarvis's answer, from the call of System 1 to its record). Beside them:
`TurnStateMachine`, `BackchannelGuard`, `HalfDuplex`, `Notices`, `TurnRecorder`,
`ConversationClock`, `line_of`.

**Contract.** In: `SpeechInput` events and transcript reads, typed lines, `StopRequested`,
`VoiceBargeIn`, `Notice`. Out: calls on `ResponderPort` and `SpeechOutputPort`; `TurnRecorded`,
`TurnStateChanged`, `TurnProvisional`, `TurnWithdrawn`, `NoticeTold` on the bus.

**One reply (D-576).** `ReplyTask` is made with what it answers: a committed draft and its
transcript, typed lines, or nothing (the turn about the notices). Construction calls
`Responder.answer`, so from the commit on his words belong to a reply that a stop can end. Its
`reply_id` is the `utterance_id` of every clause (`ClauseStarted`, `PlaybackChanged`), of the tool
events (`reply_id`) and of the assistant row, and names the reply to `ended` and `stop`. It speaks
the sentences while the user turns are written (a failed write is logged), says
`Responder.failure_line`, writes the assistant row on the channel the reply was made for and puts
turns answered `<|nothing|>` off the record. A voice that fails after words sounded stops System 1
at the cut. The row's `source` is `system1`, `interjection`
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
| reply without sound | guard, sound held | floor | guard drops it | guard, sound held |
| reply plays | guard | guard | guard | floor |
| gap in a reply | guard, sound held | floor | guard drops it | guard, sound held |
| news without sound | guard, sound held | floor | guard drops it | guard, sound held |
| news plays | guard | guard | guard | floor |

Keyboard and time:

| State \ event | typed line | stop key | time passes | news at a tick |
|---|---|---|---|---|
| `idle` | answered | `Responder.stop` | - | turn about it |
| he speaks | waits for his pause | `Responder.stop` | - | waits |
| a draft waits | words and line answered | draft dropped, idle | commit, answered | waits |
| draft of nothing | words and line answered | draft dropped, idle | silent close: commit, answered, idle | waits |
| reply without sound | stopped, line answered | stopped, idle | reply ends, idle | waits |
| reply plays or gaps | stopped, line answered | stopped, idle | reply ends, idle | waits |
| news without sound | stopped, line answered | stopped, idle, news put off | ends, idle | waits |
| news plays | stopped, line answered | stopped, idle | ends, idle | waits |

**A sound holds, a word takes the floor (D-579).** While the guard runs in a speaking state the
controller holds speech output (`hold(True)`): a silent reply and a gap ahead of the next clause
stay silent, and `is_playing()` reads False. Words take the floor at their first partial; a wordless
sound is abandoned and the reply sounds. A sound that reaches `turns.silent_close_s` with no words
counts as wordless, and the owner's mute clears the guard. A written reply shows as it comes, and
words stop it. The speech input's utterance stays open throughout, from the pre-roll on. The same
hold reaches the responder (`ResponderPort.hold`, D-581): a tool call of the reply that has not
started waits while the sound is held, words deny it, and a wordless sound lets it run.

**A typed line ends his turn (D-579).** It stops a reply. With words said in the open utterance and
a pause, one query holds them and the line. While he is saying words the line waits, and the next
pause (`start_silence_s`) commits both, with no draft. Where the open sound holds no words the line
is answered at once and the sound goes to the guard; a sound under way counts as wordless once it
has run `CHUNK_S`, one transcription chunk. `TurnController.idle` (a reload, a shutdown)
is false while a line waits.

**News (D-572).** `Notices` alone knows whether a notice was told, and when Jarvis raises news by
himself: `due` and `postpone` (`turns.notices.RETRY_S`, 60 s, assumed). A notice is told when its
reply runs to its end, or is stopped after its first sound (D-575). His words over the turn before
its first sound stop it: `Responder.stop` rewinds its query and the notices ride with his words.
A failed query is said once. Muted, notices are spoken; off the record, their turn is recorded so.

A notice lapses after a day for an agent's, after 30 minutes for a session's or the reload's,
and never for a due reminder. It is told as News below says; until then every query carries it.

**The one rule (D-563, D-569, D-570).** After `turns.start_silence_s` (0.4 s) of silence System 1
starts on the whole utterance as a draft. Speech that resumes in the pause calls
`Responder.expect_more` (a cough keeps the draft); changed words rewind it. Dropped words (the stop
key at a pause, `drop_utterance`, mute, a silent close) call `Responder.drop_draft`; an
utterance that closes unanswered publishes `TurnWithdrawn(dropped=True)`, which takes its
words off the screen. The turn
commits once a sentence or a tool call waits and the silence reaches `turns.commit_silence_s`.
After the commit, new words stop the reply at its next step boundary: completed actions stay,
unheard speech leaves.

**Example.** "Book the lab... for Thursday." The pause sends "Book the lab" as a draft; "for
Thursday" arrives and the whole utterance goes again; 1.0 s of silence commits; the reminder tool
runs; "no, Friday" over the confirmation stops it, the completed call stays in the session, and
"no, Friday" goes in after it.

**Decisions in force.** D-448 start at every pause; D-572 news is told once; D-469 a voice over
Jarvis stops him; D-533 conversation lifetime; D-556 the final pass leads at a pause; D-560 the reflex plays
first at the commit; D-563, D-569, D-570 the one rule; D-573 one rewind; D-574 a draft is the whole
utterance; D-575 one query path; D-576 one reply task; D-579 a sound
holds, a word takes the floor, and a typed line ends his turn.

**Mistakes made here.** Muting on any silent reply (round 7): silence in passing is normal; mute
is the model's act. Held-line notices, `repeat` and the quiet-room check (D-558 parts) were built
and removed by D-570: one system, no queue.

**Open.** A smarter end of turn than the fixed commit floor (parked).

**Tests.** `tests/scenarios/` (`test_reply.py`, `test_news.py`, `test_interruption.py`);
`tests/turns/` (`fakes.py` holds `drain()`); text-mode runs
(`research/notes/r16_turns_textmode.md`); evidence: `turn_taking.md`, `turn_taking_v2.md`,
`r15_turn_taking_advice.md`, `r16_turns_grep_cancel.md`, `r12_onset.md`, `r12_rewind.md`.
