# Flow: a spoken turn, end to end

1. **Hearing** (`audio`). The audio helper plays Jarvis's ring and records the microphone in one
   callback, removes Jarvis's voice (AEC3 against the block just played), and returns 10 ms frame
   records with ADC stamps. `SpeechInput` scores Silero VAD, opens an utterance with pre-roll,
   streams 0.5 s chunks to Parakeet, publishes `SpeechStarted`, `PartialTranscript`,
   `SpeechStopped` at each stop edge.
2. **Following** (`turns`). `UtteranceTracker`: after `turns.start_silence_s` (0.4 s) the state is
   `user_paused`; it reads `SpeechInput.transcript()` and, when its words differ from the draft's, calls
   `Responder.listen` with the whole utterance as a `Line`; words below `UNSURE_CONFIDENCE`
   ride along as `[Hearing]`. Speech that resumes during the pause calls `Responder.expect_more`, which
   opens a fork at the anchor (`Anchor`) ahead of the next draft.
3. **Draft** (`brain`, D-563). Every submission is a draft of the whole utterance, sent on a fork rewound to the anchor. With `reflex.enabled` (off as shipped) the reflex judges
   the same utterance and may inject its opener as a queued `speak` call. A draft's tool calls
   other than `speak` and `ToolSearch` wait at `CommitGateHook`.
4. **Commit** (`turns/turn_controller.py`). Once a sentence or a tool call waits and the silence
   reaches `turns.commit_silence_s`, the turn commits: `answer_speaking`, `SpeechInput.close`, and a
   `ReplyTask` whose `Responder.answer()` releases the draft (the gate opens its tool calls); the
   user turn is written while the reply sounds. A reflex clip, when one is picked, plays first.
5. **System 1** streams: `speak` calls become units with speech ids; tools run; `ToolCalled` and
   `ToolAnswered` go to the UI; `ExchangeRecorded` goes out when the reply is over. A reply of
   `<|nothing|>` holds the utterance open in `user_thinking` and writes no assistant turn.
6. **Speech.** `ReplyTask` reads each unit with `ReplyReader` into a `SpokenClause` for
   `SpeechOutput`, under its `reply_id`; the player publishes `PlaybackChanged` where samples reach
   the device. A failed query adds the usage or connection line.
7. **Record.** `ReplyTask` writes the assistant turn through `TurnRecorder.reply`: one row with
   `utterance_id` (the `reply_id`), `source` and `opener_text` (the words spoken, latency to first
   audio); `TurnRecorded` goes out. `Responder.ended(reply_id)` adds the reply's lines to the conversation.
8. **Stop** (D-569, D-570, D-579). A sound over a silent reply holds its sound, and words take the
   floor. New words over a committed reply (voice barge-in, the key, a typed line) stop playback at once; `Responder.stop(reply_id, cut)` marks what played, closes the reply's
   tool gate, lets an executing call answer (at most `turns.step_wait_s`), interrupts, and resumes
   a fork at `kept_point`, the latest step that completed an action or whose speech played whole.
   The new words go in after it. A reply with no sound and no finished action leaves the session,
   and the next query carries what it carried (D-575).
9. **News.** A finished session, an agent, a status line or a due intention publishes a
   `Notice`. `Notices` holds it until System 1 has it: one turn of Jarvis's own when the floor is
   free, or with the owner's next query when he speaks first (D-572).
10. **Conversation.** One session per conversation; near 500,000 tokens a background handover
    seeds the next with a summary and the last 128,000 tokens (D-039, D-533); the reflector runs
    there.

**Timing (measured).** Stop to query 0.35-0.43 s at a pause (D-556); first token 0.67-0.81 s on
short turns (2026-12-05); reflex judgement p50 29 ms.
