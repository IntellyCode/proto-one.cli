# turns: who holds the floor

**Owns.** The turn layer between hearing and System 1: `TurnController` and its state machine
(`idle`, `user_speaking`, `user_paused`, `user_thinking`, `answer_speaking`), `UtteranceTracker`
(pause timers, pieces), `SpeakerRuns` (every final is one run of the owner), `CommitSequence`
(commit, record), `ReplyRunner` and `SpokenReply` (pump units into speech), barge-in
(`Interruption`, `BackchannelGuard`), proactive speech (`ProposalQueue`, `ProposalGate`,
`Interjection`, `Riders`), `TurnRecorder`, `ConversationClock`, `HalfDuplex`.

**Contract.** In: `SpeechInput` events and transcript reads, typed lines, `StopRequested`,
`VoiceBargeIn`, `NameHeard`, notices. Out: awaited calls on `ResponderPort` and
`SpeechOutputPort`; `TurnRecorded`, `TurnStateChanged`, `TurnProvisional` on the bus.

`TurnRecorder.reply(...)` writes one assistant row per reply. Its `source` is the part that
produced the reply (`system1`, `interjection`, `agent_report`); its `opener_text` is the reflex
opener's words as heard at the start of the text, or None when no opener played or none was heard.
The `text` holds the whole heard reply, opener included.

**The one rule (D-563, D-569, D-570).** After `turns.start_silence_s` (0.4 s) of silence System 1
starts on the whole utterance since the anchor, as a draft. More words rewind the draft. The turn
commits once a sentence or a tool call waits and the silence reaches `turns.commit_silence_s`.
After the commit, new words stop the reply at its next step boundary: completed actions stay,
unheard speech leaves, the session continues from `ResponderSession.kept_point`.

**Example.** "Book the lab... for Thursday." The 0.5 s pause sends "Book the lab" as a draft;
"for Thursday" arrives, the draft is rewound, the whole utterance goes again; 1.0 s of silence
commits; the reminder tool runs; the owner says "no, Friday" while the confirmation plays; the
stop keeps the completed reminder call in the session, drops the unheard rest, and "no, Friday"
goes in after it.

**Decisions in force.** D-448 start at every pause; D-457 notices once, when the room is free;
D-469 a voice over Jarvis stops him; D-501 the sentence count belongs to the floor; D-533
conversation lifetime; D-540 drafts (amended by D-563); D-556 the final pass leads at a pause;
D-560 the reflex plays first at the commit; D-563, D-569, D-570 the one rule.

**Mistakes made here.** Muting on any silent reply (round 7): silence in passing is normal; mute
is the model's act. Held-line notices, `repeat` and the quiet-room check (D-558 parts) were built
and removed by D-570: one system, no queue.

**Complexity leaks.** Proactive speech (proposals, interjections, riders) is a second concern
beside turn-taking.

**The resume window.** A voice commit sets `TurnStateMachine.unanswered`; the answer's first audio,
an answer without audio, the reply's end or a voice barge-in clears it. Speech starting while it is
set and no audio has played resumes the committed turn (`Interruption.resume`).

**Open.** A smarter end of turn than the fixed commit floor (parked). The barge-in key cuts no
reply that has not reached its stream (pre-existing, noted 12-17).

**Tests.** `tests/turns/` (24 files; `fakes.py` holds `drain()`); text-mode runs
(`research/notes/r16_turns_textmode.md`); evidence: `turn_taking.md`, `turn_taking_v2.md`,
`r15_turn_taking_advice.md`, `r16_turns_grep_cancel.md`, `r12_onset.md`, `r12_rewind.md`.
