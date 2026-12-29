# brain: System 1 and what feeds it

**Owns.** System 1, the one Claude session that is Jarvis's mind and voice: `Responder` (listen,
answer, ended, stop) over `Conversation` (the session, rewind, `Handover` and lines) and
`ResponderSession` (the SDK session, Sonnet at `responder.effort`
medium, thinking adaptive, auto-compaction off). Around it: the speak tool (`SpeakTools`,
`SpeakStream`, `SpeechLedger`), drafts and the rewind (`Generation`, `Anchor`), context
assembly (`ContextAssembler`, `SessionPrompt`, `TurnContext`, `CoreLayers`, `BodyFacts`),
the handover (`ConversationSummarizer`), the per-exchange tool summary (`ExchangeSummarizer`, Haiku; an exchange inside an open off-the-record span gets none), and Jarvis's own MCP server
(`JarvisTools`, a `Toolset`: `mute` plus the tools handed to it, among them `speak`,
`ThreadTools.recall_thread` (threads, and interpretations of the
same names while the interpretation is on), `RecordTools.off_record`, `LexiconTools`, `OwnerTools`).

**Contract.** His words arrive as `Line(text, typed, unsure)`: `listen` takes the whole utterance
and returns the draft `Generation`, `answer` releases that draft or sends the turn's lines, or the
waiting notices, and `unsure` becomes the `[Hearing]` line. `ResponderPort` (`listen`,
`expect_more`, `drop_draft`, `hold`, `answer`, `ended`, `stop`, `failing`, `failure_line`)
to `turns`. Text outside `speak` is silent; each `speak` call is one paragraph, spoken sentence by
sentence as its JSON streams in, its line id `S<n>` reported back as `queued`, `played` or
`dropped`. `<|nothing|>` alone means stay silent.

**Further sections.** `Brain(sections=...)` hands `ContextAssembler` callables that each write one
section of the session prompt, after the thread index; the interpretations arrive so
([interpretation](interpretation.md)).

**Holds (D-581).** `Responder.hold` makes a tool call of the running reply wait at the gate while a
sound of his holds the reply: a call that has not started is denied when words follow and runs when
the sound proves wordless; a call already running finishes.

**One query path (D-575).** Every query is a `Generation` run by a task of the responder. Its
reply ends with `ended` or `stop`, each naming its `reply_id` (one whose audio played whole also
ends when the next is asked), and then its told notices, his words and the words said aloud
join `Conversation`'s lines. A reply stopped before any sound or finished action is withdrawn: the
session returns to the point before its query, and the next query carries what it carried.
`Anchor` holds that point and the waiting fork; `Conversation._rewind` is the one method that
continues the session from a point, on a fork (tried twice) or a fresh session. `expect_more`
opens the fork early; `drop_draft` takes his words back.

**What he heard (D-577).** The session reads its `speak` calls as heard. A cut reply, a speak
line kept for a later action and a reply the voice failed on put `[Said aloud]: <heard>` (or
`(nothing)`) at the head of the next message. A usage or connection line (`failure_line`) joins
`Conversation`'s lines and reaches System 1 in the next session prompt. `TurnContext.previous_line` feeds the
reflex opener from the turn log.

**Example.** The owner says "what's on my calendar". At the pause `Responder.listen` sends the
utterance as a draft on a session fork; with `reflex.enabled` the reflex injects "Let me check, sir." as a
queued speak call;
Sonnet calls `calendar_events` (held at the commit gate until the turn commits), then
`speak("You have the lab at two.")`. A barge-in after the tool answered keeps the tool result in
the session and rewinds the unheard speech (D-570). A pause he talks over instead sends the whole
utterance again, on the session rewound to the anchor.

**Decisions in force.** D-477 lean Jarvis; D-478 the Mac set behind ToolSearch; D-492 unheard
reply leaves by a rewound fork; D-573 one rewind; D-575 one query
path; D-504, D-523 System 1 holds Claude Code's default tools; D-505 to
D-507 agents in place of the CLI `Agent` tool; D-508 one transcript on disk; D-512 the prompt
tree; D-515 every tool call records its action; D-525 prompt rework; D-533 conversation lasts as
long as the session; D-546 the memory pass reads exchange summaries; D-550 three kinds of turn;
D-557 the reflector keeps threads; D-558 the speak tool; D-563 every submission is a draft, tools
wait for the commit; D-574 a draft is the whole utterance; D-577 `[Said aloud]` only where the session cannot know; D-565 the reflector keeps agreed text and closes threads by the next step;
D-569, D-570 a stop keeps exactly what happened.

**Mistakes made here.** Dropping System 1's sentence before a tool call (rounds 7 and 9): that
sentence keeps replies instant; speech is shaped by prompts. A cap on `MEMORY.md` below its
working size (round 13): the file reached it in a day. Development context written into prompts
(round 13): stale counts and one-incident rules; a prompt states its agent's task once.

**Complexity leaks.** `brain` does four things: the live session, context assembly, the background
summarisers and the tool servers. `JarvisTools` and the small tool classes are a tool layer of
their own. A candidate for a split: `brain/tools`.

**Open.** `between_tools` thinking waits for a CLI that accepts it (0.82 s against 1.93 s to
first text, 2026-12-05).

**Evidence.** `speak_study_current_path.md`, `speak_study_interrupt.md`, `r7_mute_measure.md`
(the `mute` replies), `held_lines_study.md`.

**Tests.** `tests/brain/`; live: `tests/brain/test_live_*.py` (`-m sdk`). Prompts:
`config/prompts/responder.md`, `handover_summary.md`, `exchange_summary.md`. The reflector is
documented in [reflector](reflector.md).
