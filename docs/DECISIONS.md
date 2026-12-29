# Decisions

The key decisions in force, by D-id. Each says what was chosen, its reason, and where it answers
a mistake. An id is stable: dossiers in `docs/ai/` cite decisions by it. The file holds the lean
Jarvis (D-477 onward) whole and the earlier decisions still in force in short form; entries about
the full design (System 2, workers, the panel, speakers, curiosity, the night passes, lessons) and
entries superseded later left on 2026-12-18.

Paths under `research/`, `plans/` and `.claude/`, commit ids and the tag
`full-jarvis-2026-11-26` cited in this file name the private development record.

A new entry goes at the end:

```
## D-NNN <the decision as a statement>
**Status:** accepted, <date>, <who decided>. Supersedes / amends <ids>.
**Decision:** what holds now, concretely.
**Reason:** why, with the measurement or the owner's words.
**Answers:** the mistake or failure it prevents a repeat of, when there is one.
```

---

# Earlier decisions in force (2026-11-06 to 2026-11-23, condensed)

## D-009 Half-duplex is the fallback with echo cancellation off
With `audio.echo_cancel` off the microphone is muted while a player lane plays and 300 ms after.
Echo cancellation on is the shipped path (D-463, D-465, D-472).

## D-012 The Claude CLI uses the owner's login
`claude.config_dir` unset: sessions use the owner's existing Claude login and `~/.claude/projects/`.
Stateless roles set `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`. Keychain stays untouched.

## D-016 claude.ai connectors stay out of every session
`strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`. **Reason:** the connectors cost
about 41.6k tokens per session (a read fell from $0.21 to $0.022) and put mail tools in reach.

## D-021 Lexicon: greedy decoding plus a post-hoc matcher
A matcher runs once on each final: exact term protects, active alias replaces, then a spelling
(0.55) plus phonetic (0.45) score over active terms, threshold 0.30 (0.12 for ordinary words).
Partials stay raw. Measured 101 of 126 term occurrences right, 0 wrong.

## D-027 Schema migration with a verified snapshot
`PRAGMA user_version` versions the schema; before a step the migrator copies the database through
the backup API, checks row counts, and rolls back on any mismatch, keeping the snapshot.

## D-039 Rolling context window for System 1
Auto-compaction off. At 500,000 tokens a background handover seeds a new session with a summary
of everything before the last 128,000 tokens plus those tokens verbatim, swapped in at a turn
boundary; a forced handover at 800,000. (The 10-minute reset it named left with D-533.)

## D-040 Cost caps are runaway guards sized from measured costs
A per-session cap is at least 10 times the highest measured normal cost (floor $0.50); a daily cap
at least 20 times a heavy normal day. **Answers:** caps set from wishes stopped normal work.

## D-046 Every store reads back what it wrote before commit
Each write reads back every column inside its transaction and raises `LostWriteError` on a
mismatch. **Answers:** verifiers reproduced silent lost writes in round 2.

## D-048 One listening gate, awake by name
`Listening` holds the gate and its reason. It closes after `listen.idle_s`, at the mute key, or
on a reply that called `mute`. While closed the microphone keeps running into the name search;
a hit reopens one utterance from the start of the sentence carrying the name.

## D-051 The owner's repeat activates a lexicon alias at once
A correction repeated in one conversation, or a typed spelling after a mishearing, activates the
alias immediately. **Answers:** the two-conversation floor kept his corrections out.

## D-065 The paradigm: lines of `[tag]: text`, and `<|nothing|>` for silence
Every prompt and context is lines `[tag]: text`, rendered through `signals/`. System 1
replies `<|nothing|>` alone when the speech is meant for someone else or needs nothing.

## D-067 Model output reaches the speaker whole; prompts state positive rules
Code keeps every line a model returns; `ReplyReader` only recognises `<|nothing|>`, strips
markdown and closes unfinished text. Behaviour comes from prompts written as positive rules;
`tests/personality/test_prompt_phrasing.py` lists the reviewed negations. **Answers:** word caps
and validators cut meaning out of replies.

## D-068 The wake reads punctuation (the comma rule)
A name wakes the gate when a comma stands directly before or after it, or it is a sentence of
its own. No word list. "I told Max about Jarvis" stays closed. Denis chose this rule; it changes
only on his word. D-539 adds the address classifier for the muted gate.

## D-090 Language judgement belongs to the models
Code moves text, records facts, routes events and measures time; every judgement of what words
mean is a model's, made in its prompt.

## D-091 Every loop ends, and the loop watch reports a stall
Data-driven loops advance at least one step per pass. `LoopWatch` writes every thread's stack to
`data/logs/stalls.log` when the event loop stands still past `turns.loop_stall_s`.

## D-092 Constant work per audio block
Partial jobs merge, the utterance buffer grows in place, the lexicon fix covers only the tail
(`audio.partial_tail_words`), the name search starts from its last word: the tenth minute of
speech costs what the first second does.

## D-093 Long speech is transcribed in bounded windows
`WindowedPass` cuts at the longest silence in a window's second half, joins on the utterance
clock, clears MLX's cache between windows.

## D-094 System 1 mutes itself with the `mute` tool
Muting is the model's act. A silent reply to a passing remark keeps Jarvis listening.
**Answers:** round 7 muted on any silent reply.

## D-098 Typed in, typed out
`SpeechRouter.say` is the one show-or-speak switch: a typed turn is answered on screen, a spoken
turn through TTS.

## D-103 The log records events; words live at DEBUG
INFO holds events, decisions and errors; DEBUG adds what was heard and written. Log files 0600,
directories 0700. (D-547 sets the two files.)

## D-104 Downloads and dependencies are pinned
Model downloads pass pinned revisions or SHA-256; runtime dependencies carry `==` versions from
`uv.lock`.

## D-111 The session policy travels in a settings file
`WorkerPolicy` writes a 0600 settings file with `permissions.deny` (`Read`/`Edit` per credential
pattern, `//abs` form) that every session loads; the same rules back `FolderPolicyHook`.

## D-162, D-180 Off the record is a span; kept turns are one condition
`off_record` marks the conversation's turns until the owner's word or the conversation's end.
`memory/kept_turns.py` is the one SQL condition every pass reads (on the record, not forgotten).

## D-185 Tests check deterministic code
Prompt and document wording stays out of the suite, apart from the guards: the negation list, the
banned internal terms, the `{owner}` placeholders, every prompt loads.

## D-201 Builders and a lifecycle compose the application
`JarvisApp.run` builds one `AppParts` through `CoreBuilder`, `ToolsBuilder`, `MindBuilder`,
`VoiceBuilder`; `AppLifecycle` owns start, wait, reload and close.

## D-204 Control events stay; telemetry drops its oldest
At a subscription's bound a lossy event (`VadFrame`, `PartialTranscript`) drops; control events
are held. **Answers:** VAD frames at 31/s pushed a typed line out of a full queue.

## D-224 Credentials stay closed
The enclave every session shares states that credentials, keys and shell configuration stay
closed to Jarvis and every task it starts; the deny list enforces it.

## D-231, D-233 The suite runs on two workers, each test time-limited
`-n 2` (33.7 s against 54.3 s serial). `pytest-timeout`: 60 s, 600 s for `models`, `sdk`, `perf`.

## D-275 One access rule
`paths.data_dir` is closed to every session apart from `data/workspace`; `access.deny_read` is the
per-Mac deny list, applied through `FolderPolicyHook` and the settings file.

## D-286, D-308 The `mac` package covers the apps' scripting surface
One class per file under `src/jarvis/mac/`, each app behind its switch. A coverage feature uses
the app's scripting dictionary as its checklist (Music, Calendar, Reminders, Mail in full).
**Answers:** a proposal covering a third of the dictionaries was approved in round 10.

## D-292 The focus keeper gives the front back
An act on an app returns the front to the app the owner worked in.

## D-296 One assistant name
`listen.name` is the one source; prompts use `{name}` and `{owner}`.

## D-298 `config/local.yaml` loads by itself
The owner's override merges key by key over `config/jarvis.yaml`; `--config` names another file.

## D-301 `--` follows every osascript script
Model text reaches a script as argv, whole; `-e…` arrives as one argument.

## D-427 One predicate for "Jarvis is speaking"
`SpeechOutputPort.speaking()` (an utterance is open) answers every decision whether Jarvis
speaks; `audio_started()` answers whether its audio began.

## D-448 System 1 starts at every pause
After `turns.start_silence_s` of silence System 1 starts on the transcript so far; no end-of-turn
model sits on the path. Claude's first-token time is the pause before Jarvis speaks. (The draft
and commit rules are D-563, D-569, D-570.)

## D-451 The session bridge reaches the owner's Claude Code sessions
`sessions/` reads the registry and transcripts and writes to a session's socket; a finished
session reaches System 1 as a proposal. (D-527, D-541 set sending and watching.)

## D-457 Items reach System 1 once and wait for the room
Every notice enters System 1's session once, when the turn state is idle; one that arrives while
the owner speaks rides with his next query.

## D-463, D-465, D-472 Echo cancellation on a plain microphone, in its own process
One livekit AEC3 per run on a 24 kHz duplex stream, both sides resampled to 16 kHz in the same
callback, run by the audio helper process over shared-memory rings.

## D-466 A role runs on any Claude model id
`claude.roles.*` takes `haiku`, `sonnet`, `opus` or a full id; shipped defaults stay `sonnet`.

## D-469 A voice over Jarvis stops him
While Jarvis speaks the room is assumed quiet: voice above the foreground gate for
`audio.barge_in_ms` (300 ms, Denis) within a 1 s window interrupts.

## D-470 Global keys for interrupt and mute
Option+Command+` interrupts, Control+Command+M mutes, from any app, through Carbon hot keys in a
helper process (no Accessibility permission, every layout).

## D-473 One toolkit for helper processes
`jarvis.helpers`: spec on stdin, ready within 10 s, restart on unplanned exit, stop after three
exits in 60 s.

## D-049 The muted path transcribes speech segments with the shared Parakeet
Silero segments the muted microphone and the one streaming Parakeet feeds the name search: 31-57% of one core on continuous speech, no second model loaded.

## D-077 Pocket TTS stays after the listening test
Pocket TTS is the shipped voice; later tests (Phonon, Qwen 1.7B, LuxTTS, 2026-12-04) sounded as flat.

## D-125, D-128 Intentions: what Jarvis holds to do later
An intention is held in the `intentions` table and proposed when due; a reminder closes once delivered. D-557 keeps clock intentions only.

## D-211 The lexicon holds no fillers
Filler words stay out of the lexicon and are never corrected.

## D-453, D-459 Jarvis's sessions carry the entrypoint `sdk-py-jarvis`; session messages follow the owner's words
The registry tells Jarvis's own sessions from the owner's by entrypoint; a message to a session carries what the owner asked, in his words.

## D-458 The submitted turn shows when System 1 starts on it
A provisional line turns full colour at `TurnReceived`, System 1's first event on that utterance.

## D-461 The owner's skills are the one source of skills
Every session loads the owner's plugin; learned skills join it (D-499, D-522).

## D-471 The character is one essay from a preset
The character is one essay with no required headings; every reader takes it whole. D-548 makes a preset a name whose files load directly.

## D-475 Jarvis follows the conversation in real time
System 1 hears the room as one continuous session; each pause sends the words since the previous
piece. Its draft, commit and stop rules are now D-563, D-569 and D-570.

## D-476 Transcription mode
Control+Command+Z records everything heard into the owner's cursor while Jarvis stays muted.
(D-536 sets record-and-paste-once.)

---

# The lean Jarvis (D-477 onward)

## D-477 The lean Jarvis

**Status:** accepted, 2026-11-26.

**Decision:** Jarvis is one listening, speaking System 1 session on the owner's Mac that acts
through the Mac tools and hands long work to Claude Code subagents. The packages `reflection`,
`workers`, `cores`, `panel`, `show`, `heartbeat`, `lessons`, `character`, `sleep`, `night`,
`findings`, `places`, `wiki`, `vision` and `people` leave with their wiring, config sections,
prompts, contracts, tests and documentation; the UI holds the brain and transcript views. Every
voice is the owner's: `SpeakerRuns` makes each final one run of the owner. `OwnerTurn` reads the
owner's answer to a read-back as the latest user turn since it. `intentions/` stays and carries
Jarvis's own reminders beside the Reminders app. The full design lives at the tag
`full-jarvis-2026-11-26`.

**Why:** a day of real work showed the instant answers in place as the value and System 2, the
workers, the panel and the passes as interruptions and tokens; the owner chose subtraction on a
branch with the full version tagged.

## D-478 System 1 carries the full Mac set behind ToolSearch

**Status:** accepted, 2026-11-26.

**Decision:** `MacTools.tools()` returns every tool of every switched-on app set, and System 1's
`jarvis` server serves them beside the screen, transcription, `mute`, `reload`, intention and
Claude Code session tools. With `responder.tool_search` on (the shipped default) the session sets
`ENABLE_TOOL_SEARCH=true` and holds `ToolSearch`, so each schema loads when System 1 first reaches
for it. Every tool runs at once except sends: a send tool stages its send through `ApprovalGate`
and returns the full read-back as its tool result, and the owner's next yes, typed or spoken,
releases it through `confirm_action`. Delete runs at once.

**Why:** System 1 acts on the Mac itself, and on-demand loading keeps the session prompt small
while the whole tool set stays in reach.

## D-479 One read boundary, writes under auto, the foreground gate for barge-in

**Status:** accepted, 2026-11-26.

**Decision:** one `ReadCheck` on Jarvis's root and deny list answers every Mac tool's read and
write, by the same rules as the session's `FolderPolicyHook`. Under `claude.permissions: auto`
System 1's session opens in auto permission mode and writes in the folders of
`responder.write_folders`; under `safe`, or with the list empty, it reads only. `ForegroundGate`
stays as the level check of voice barge-in: speech over playback that it admits for
`audio.barge_in_ms` publishes `VoiceBargeIn`.

**Why:** results land as editable files in the owner's folders, the root and deny list stay the one
boundary for every tool, and barge-in needs a guard against residual echo.

## D-482 Background subagents and the turns the CLI runs by itself

**Status:** accepted, 2026-11-26.

**Decision:** System 1 holds `Agent`, and the responder session alone runs background tasks
(`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` stays on every other session). `SdkSession.aside()`
reads the stream between queries and sets aside each task notification as `TaskEnded` and each
turn whose `ResultMessage` carries an origin other than `human` as `InjectedReply`; inside an
`ask()`, every message before the echo of the asked prompt goes aside too, so each `ask()` reads
its own answer. A `TaskEnded` publishes `SubagentFinished`, which plays no sound. System 1 decides
from the prompt: by default it replies `<|nothing|>` and keeps the result for when the owner asks;
when his request said to tell him, it tells the result; when it said to ping him, it calls the
`chime` tool (`SelfTools`), which plays the configured on sound (Glass) through `Cues.chime()`,
and replies `<|nothing|>`. When the subagent ended between queries, System 1's reply to it,
written by the CLI's own turn, waits for the floor as a `status` proposal and
`Responder.inject` speaks it as written (a `<|nothing|>` reply speaks nothing); when it ended
during a query, that reply carries the report.

**Why:** long work runs beside the conversation, and the owner's request sets how it reports.
Measured: a subagent that ends
while the session is idle starts a CLI turn with origin `task-notification`; one that ends inside
a running turn reports inside it.

## D-483 The owner's skills and external MCP servers reach System 1

**Status:** accepted, 2026-11-26.

**Decision:** the responder session loads `Skills.plugins()`, the plugin root
`skills.owner_plugin_dir`, for System 1 and its subagents. The owner's Claude Code skills reach it
through a plugin folder that holds one link, `skills`, to `~/.claude/skills`, so the session loads
that skills folder and nothing else from `~/.claude`. Sessions run with
`CLAUDE_CODE_DISABLE_ATTACHMENTS=1`, so the CLI's skill listing is absent; the session prompt
carries "## Your skills" instead: one `plugins:<name>: <description>` line per skill, read from the
front matter of each `SKILL.md`, written at session start and after the handover. `responder.mcp_servers` are served beside
`jarvis` by name (Fusion 360's add-in as `{type: http, url: http://127.0.0.1:27182/mcp}`, set in
`config/local.yaml`); `safe` mode allows each server rule `mcp__<name>`, and under `auto` the
permission classifier judges each call.

**Why:** the memory pass writes its skills into `~/.claude/skills`, and the owner's own tools are
Jarvis's tools. Measured: a session whose HTTP server refuses connection opens in 0.5 s, reports
the server as `failed` and answers.

## D-484 Acknowledge, report progress rarely, close with the result

**Status:** accepted, 2026-11-26. Replaces the lean character line "results, not conversation".

**Decision:** `responder.md` asks for one short acknowledgement before the first tool call, a
short progress line now and then over many tool calls, and one closing sentence with the result.
Quick work is done in place; long work goes to a background subagent with a brief, its result is
named in one line when it finishes and described when the owner asks. Thinking aloud: "Some of
what {owner} says is him thinking aloud. When it is, set the current work aside for that turn and
help him think each part through." `PARADIGM.md` names the one session and its subagents and the
`[Status]` tag.

**Why:** Denis's decisions of 2026-11-26.

## D-485 The Mac tools as a stdio MCP server

**Status:** accepted, 2026-11-26.

**Decision:** `src/jarvis/mac_mcp/` serves `Mac`'s tools over stdio (`python -m jarvis.mac_mcp`,
script `jarvis-mac-mcp`), built from the same tool classes Jarvis serves in-process. A YAML file
(`--config`) sets the owner, time zone, read and write folders, deny list and the `automation`
switches. A staged send runs inside its own call; the five staging tools (`mail_send`,
`whatsapp_send`, `whatsapp_send_file`, `safari_submit`, `safari_click`) carry `destructiveHint` and
`openWorldHint`, and a Claude Code session lists them under `ask` in its permissions, so Claude
Code's prompt is the owner's yes.

**Why:** every Claude Code session gets the Mac tools, and the owner's yes stays one step before a
send.

## D-486 The Terminal tools

**Status:** accepted, 2026-11-26.

**Decision:** `automation.terminal` serves `terminal_run(folder, command)`, which opens a Terminal
window in `folder` and runs `command` through AppleScript `do script`, `terminal_type(window,
text)`, which enters a line in a window's selected tab, and `terminal_windows`. Every command runs;
the folder must exist. Terminal's scripting needs the Automation permission only.

**Why:** Claude Code and any shell command start from Jarvis's voice, and `do script` needs no
Accessibility.

## D-487 Safari upload through the page

**Status:** accepted, 2026-11-26.

**Decision:** `safari_upload(tab, path, selector)` reads the file under the read rules (up to
20 MB), sends it in base64 chunks of 192,000 bytes, one `do JavaScript` call each, into a page
buffer, builds a `File` in a `DataTransfer`, assigns `files` to an `input[type=file]` and
dispatches `input` and `change`; any other element receives `dragenter`, `dragover` and `drop`.
The tool reads the input back and compares name and size. Tests run the page scripts under node with stub pages.

**Why:** the page route works with Safari in the background and needs no Accessibility.

## D-488 The send tools check in two steps themselves

**Status:** accepted, 2026-11-26. Replaces the send approval of D-477 (`ApprovalGate`,
`confirm_action`, `drop_action`) and of D-485 (`ImmediateSends`, the client's `ask` rule).

**Decision:** `mail_send`, `mail_redirect`, `whatsapp_send`, `whatsapp_send_file`, `safari_submit`
and a `safari_click` that submits a form take an optional `confirm` code, through one
`SendApproval` (`mac/send_approval.py`) that `Mac` builds for Jarvis and for the stdio server. A
call without `confirm` returns the full preview and a one-time code bound to the tool and exactly
that preview, valid 10 minutes. A call with the matching code sends once and answers the outcome;
an unknown, used, expired or mismatched code refuses and is spent. The tools carry
`destructiveHint` and `openWorldHint`, and each description tells the caller to send only after
the owner asked for the send, to show him the preview and to call again with the code after his
yes. System 1's prompt carries the same rule. Delete and every other tool run at once.
`mail_redirect` sends in the owner's name and joins the four tools.

**Why:** the check lives in the tool, so every client gets it with no client-side rule and no
state in Jarvis.

## D-490 Transcription v2: the collection, the caret, sessions, joins and the key tap

**Status:** accepted, 2026-11-26.

**Decision:** the clipboard collection lives in `Transcription`: the next piece that finds a
field goes in with the collection in front of it, and the collection clears. Each piece goes into
the field `TextTyper.focus` reports; a session is one field (app and Accessibility element), a
different field starts a new session, and the same field continues it. `TextTyper.insert`
collapses a non-empty `AXSelectedTextRange` to its end before the paste and holds the piece back
where the selection stays. A piece that starts with a lowercase letter after a session piece
ending in one full stop continues a sentence the transcriber split at a pause: `TextTyper.replace`
puts the last piece, its full stop dropped, joined with the new piece, in place of the last
piece, while that field holds the focus with the caret and no selection right after it and no
`OwnerTyped` or `FieldFocused` came since. The replace sets `AXSelectedText` over the piece's
range where the field takes it (amended by D-502). The
hot-key helper runs `KeyTap`, a listen-only Quartz event tap for key downs and mouse downs under
Input Monitoring, written in `ctypes`, and reports `typed`, `paste` (Command-V) and `focus`
(a click); every event `TextTyper` posts carries `OWN_EVENT` as its source user data, and the tap
skips those. A tap that cannot start reports `off`. Input Monitoring access and the request path follow D-502.

**Why:** every word heard reaches the field once and in order, and Jarvis edits only text it
pasted and the owner has left alone.

## D-491 Tool calls are never held

**Status:** accepted, 2026-11-26. Supersedes D-480 and D-489 in their hold.

**Decision:** `CommitHold`, its `PreToolUse` hook, `HOLD_TIMEOUT_S`, and every arm, release and
cancel path leave the code, with their config, docs and tests. A tool call of a listening reply
runs the moment System 1 makes it, while the owner talks or after. The 3 and 5 sentence rule
(`turns.interrupt_sentences`, `turns.queue_sentences`) is unchanged and sets what System 1 has
seen when it acts. The first tool call of a listening reply marks the reply ready with outcome
`tool`. `config/prompts/responder.md` carries the rule for acting: with each piece of his speech
System 1 judges whether the instruction is complete enough to act on or whether he is still
building it, acts once it is complete, and takes no actions after a request to hold off until
he says to go ahead.

**Why:** the sentence rule fixes what System 1 has seen when it acts, and the prompt decides
whether it acts.

## D-492 An unheard reply leaves the session by a fork rewound at the owner's onset

**Status:** accepted, 2026-11-26. Amends D-481 and the `[Listening]` line of the listening reply.

**Decision:** the `responder` role persists its session transcript: its options carry neither
`--no-session-persistence` nor `CLAUDE_CODE_SKIP_PROMPT_HISTORY`; every other role keeps both.
`SdkSession.point` holds the session id and uuid of the latest main-thread assistant message, and
`SdkSession.tasks` the tasks the CLI process runs. Each query records its framed text (`sent`) and
the session's point when it started (`anchor`) on its `Reply`. `Responder` reads `SpeechStarted`
on its own bus subscription. At an onset, while a listening reply has sent its query, released no
unit, run no tool call, and writes or holds speech, and the live session runs no background task,
`SessionFork` (`brain/session_fork.py`) opens `ResponderSession.fork(anchor)`: the same settings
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

## D-495 The transcript is the main view; tool calls are collapsible blocks

**Status:** accepted, 2026-11-26.

**Decision:** the Textual screen opens on the transcript (`VIEWS = ["transcript", "brain"]`). Turns
draw under `Denis` and `Jarvis`; each `[Action]` line of an `ExchangeRecorded` draws as a one-line
block (glyph, tool name, arguments cut to the pane width) that Enter with the view
focused opens to show the result. A click on a block toggles it; Ctrl-O opens every block and, with all
open, collapses every block; the scroll position holds. Tab and Shift-Tab choose the block. The input prompt `❯` sits at
the bottom and keeps focus. The status bar keeps its three slots and the muted and transcribing
marks. The line UI keeps its `You` label.

**Why:** the owner reads a conversation with actions the way he reads a Claude Code transcript.

## D-496 The Brain view draws the parts that remain

**Status:** accepted, 2026-11-26.

**Decision:** the Brain view is the first view and the screen opens on it (`VIEWS = ["brain",
"transcript"]`). The die holds the performance cores, GPU, system cache, enclave, audio ADC and DAC
and power manager. The image processor and clock PLL blocks, their captions and the system-to-block
entries of the cut reflection, heartbeat, vision, maintenance and worker systems are gone.

**Why:** every block shows a part that exists after the cut.

## D-498 One memory file, read whole, kept by a memory pass

**Status:** accepted, 2026-11-26. D-510 amends the model, the reply, the cap and the start and
shutdown timing.

**Decision:** `data/memory/MEMORY.md` holds everything Jarvis remembers about the owner, and
`CoreLayers` places it whole under "## My memory" in every System 1 session prompt, after the
home section. `MemoryPass` runs on the `memory` role (Sonnet, effort medium, no tools) at
shutdown within `memory_file.shutdown_timeout_s`, at each handover as the summary is folded, and
at start, where it catches up turns a cut-short pass left and System 1's session waits for it up
to `memory_file.start_timeout_s` before it opens, the rest running on in the background. Each run reads the kept turns after
the stored `memory_pass.last_ts`, the latest `memory_file.max_turns`, and rewrites the file
whole: it adds, edits, merges and deletes lines, within `memory_file.max_chars`; a reply over the
cap goes back once to be shortened. The file has three sections with three rules. Facts hold what
stays true until it changes (people, projects, the owner's devices and their specs, decisions
taken); the pass edits a fact when it changes and records no one-off event. Standing preferences
hold each preference with its scope ("when designing CAD"); a preference enters when the owner
states it as standing ("from now on", "always", "I prefer") or when it recurs across
conversations, and a preference about one kind of task goes to that task's skill by the D-499
path. Recent holds at most 15 dated lines (`RECENT_LINES`) on what is going on lately and how it
feels; older lines are condensed, then dropped. `## Corrections waiting for a skill` and
`## Proposed rules` follow. `MemoryFolder.write` refuses a file without these sections in this
order or with a Recent section over its cap. Jarvis acts first unless a standing preference says
otherwise. A stored reply moves the mark; a failed run leaves its turns
for the next.

Seed: `MemorySeed` writes the first file in one Sonnet query from the active facts, preferences,
lessons, stances and notes, the persons and the gist titles of the old database (opened
read-only) and the latest `memory_file.max_turns` turns, condensed to the three sections. It runs
at the first start when `MEMORY.md` is absent, and as `uv run jarvis memory-seed`, which exits 1
when the file exists.

**Why:** System 1 reads the file at session start and after the handover, so a pass at those
moments keeps every session current with one model call per conversation.

## D-499 Learned skills in the shared skills folder, owned by a manifest

**Status:** accepted, 2026-11-26.

**Decision:** the same pass learns from the owner's corrections per kind of task. The first
correction of a kind waits in the memory file under "## Corrections waiting for a skill"; the
second creates a skill from the owner's skill-template (read from `memory_file.skills_dir`,
`~/.claude/skills` by default) carrying both as mistake entries; a skill the pass owns gains one
entry per later correction or stated practice. A pattern
across entries becomes a rule line marked *(proposed)*, listed under the memory file's
"## Proposed rules"; the owner's yes or no in conversation reaches the next pass, which promotes
or deletes it. `data/memory/skills.json` lists the skills the pass created; `MemoryFolder.write`
edits those, creates new ones, and changes any other existing skill only when the reply quotes
the owner's words naming that skill and the words stand in a user turn of the run. System 1
loads the shared folder through `skills.owner_plugin_dir`.

**Amended (2026-11-26):** the skills folder is a git repository. `SkillsHistory`
(`memory/skills_history.py`, used by `MemoryFolder`) commits the owner's uncommitted changes as
`Owner edits` under the repository's default identity at each pass run and before the pass writes
a skill; each skill the pass writes is its own commit, authored and committed by
`Jarvis <jarvis@localhost>`, with the pass's `summary:` on the skill's path line as its message.
A skills folder without a repository logs one INFO line and writes without history; a failing git
command logs a warning and the write stands.

**Why:** every Claude Code session shares the skills, the owner never has to write one himself,
and his own skills change only on his word, enforced in code.

## D-500 Off the record, taught words and silent turns stay out of memory

**Status:** accepted, 2026-11-26. Extends D-498.

**Decision:** System 1 holds two tools beside its others, served through `Brain`'s `extra` hook by
`MindBuilder`. `off_record` (`RecordTools`, `brain/record_tools.py`) takes the conversation off
the record: with `on` true it marks the asking turn and opens the turn log's span on the
conversation (`TurnLog.begin_off_record`), after which `TurnLog.append` stores every turn of that
conversation with `off_record` set; with `earlier` true the two turns before the asking turn join;
`on` false ends the span, and a new conversation starts on the record. `kept_turns` leaves
off-record turns out of `MemoryPass`, `MemorySeed` and every other pass. `lexicon_correct`
(`LexiconTools`, `brain/lexicon_tools.py`) calls `Lexicon.correct_now(heard, meant)`: `meant`
becomes an active term with source `correction` when its spelling is new, `heard` an active owner
alias of it at confidence 0.9 (`LexiconStore.upsert_alias`), and the matcher reloads; a `heard`
that is a single ordinary word or spells a stored term stays as heard. A reply of `<|nothing|>`
marks the user turns it answered off the record (`CommitSequence`, `TurnRecorder.withhold`), so
speech meant for someone else stays out of memory; `memory_pass.md` states that the memory
records what the owner said to Jarvis and about himself.

**Why:** the full Jarvis (tag `full-jarvis-2026-11-26`) held both tools; the stored columns and
the lexicon matcher remained after the lean cut. One `off_record` flag serves both kinds of
withheld turn, so every reader of kept turns honours both.

## D-501 The sentence count belongs to the floor; queued pieces wait for a boundary

**Status:** accepted, 2026-11-26. Amends D-480 and D-491.

**Decision:** The responder counts the owner's sentences with `count_sentences`
(`audio/sentence_count.py`): runs of `.`, `?` or `!` before whitespace or the end, where a dot
closing a known abbreviation (e.g., i.e., etc., vs., cf., Mr., Mrs., Ms., Dr., Prof., St.,
approx., incl., and No. before a number, with or without the inner dots and spaces of "e. g.")
counts zero. The count and the queue return to zero when a reply's audio starts playing
(`PlaybackChanged(playing=True)` with an utterance id on the responder's bus subscription;
cues carry no utterance id and publish nothing) and when the conversation ends. A piece queues
once the count reaches `turns.interrupt_sentences` and a listening reply exists, whatever its
utterance. Queued pieces leave at the running reply's next boundary: a tool call in flight takes
them into the running query through `ResponderSession.append` (`SdkSession.append`), where they
join the turn; the first text of the reply (`on_text`) cuts the reply and sends the queue as one
piece; `turns.queue_sentences` (5) and the commit send the queue as before. The reply carries the
utterance of its latest piece, and an appended piece joins its exchange and its `sent` text.
`SdkSession.append` owes one replayed echo per appended prompt and ends the ask at the first
`ResultMessage` once nothing is owed.

**Why:** the owner's flow is the scarce resource. A sentence count that restarts at each
utterance lets a resumed utterance interrupt the reply again; the floor is Jarvis's reply
playing. A tool call is the one moment a prompt joins a running turn (research/notes/r11_ko_sdk.md
A6 and A9, re-checked by the marked `sdk` test in `tests/sdk/test_live_gateway.py`), and the
start of the reply's text is the moment a cut costs nothing the owner has heard. A `No.` outside
the number position ends its sentence, since "no." is also a complete answer.

## D-502 The collection always arrives; joins run only where text is replaced in place

**Status:** accepted, 2026-11-26. Amends D-490. Amended by D-519 (the join).

**Decision:** a piece that lands in a field brings the whole waiting collection in ahead of it,
whatever the collection's age. `listen.transcribe_collect_s` starts a fresh collection only for a
piece that itself collects (no field), and every discarded collection logs at INFO with its
length and age. `TextTyper.replace` sets `AXSelectedText` and returns None where it is unsettable;
`TextField.replaces`, read in `TextTyper.focus` from the settability of `AXSelectedText`, gates
the join in `Transcription`, so Terminal and other fields that refuse the set take each piece in
order with no join. The backspace path and `DELETE_KEY` leave. The hot-key helper's ready line
carries `access` (`CGPreflightListenEventAccess`) beside `tap`; `GlobalKeys` logs
`Key tap: on|off, Input Monitoring granted|missing` once per helper start, sends
`{"tap": "request"}` at the first transcription start while access is missing, and the helper
recreates its tap after the request (`KeyTap.restart`) and reports `{tap, prompted, granted}`.
Each tap event logs `Key tap: typed|paste|focus` at INFO while transcription is on and at DEBUG
otherwise.

**Why:** every word dictated reaches a field in order, and edits touch only text that a field
accepts as an in-place set.

## D-503 The transcript draws the owner as You and the owner's name comes from the owner

**Status:** accepted, 2026-11-26.

**Decision:** the owner's turns draw under `You` in the transcript view and the live text; no
person's name sits in UI code. A blank line precedes each turn whose speaker differs from the
previous entry and the first tool block after a turn; the blocks of one turn stay together.
System 1 holds the tool `owner_name(name)` (`OwnerTools`, `brain/owner_tools.py`, served through
`Brain`'s `extra` hook by `MindBuilder`), which records the name through `OwnerName.learn`;
`responder.md` tells System 1 to call it when the owner gives his name or what to call him. The
reply states that the name holds from the next session, since prompts read the label when a
session opens.

**Why:** `OwnerName.label` is the one source of the owner's name for prompts and records, and the
transcript names the owner by role.

## D-504 System 1 holds every default Claude Code tool under `auto`

**Status:** accepted, 2026-11-26.

**Decision:** under `claude.permissions: auto`, `ClientFactory` opens System 1's session with
`tools={"type": "preset", "preset": "claude_code"}` (`--tools default`) beside its MCP servers.
`disallowed_tools` holds `Agent`, `TaskOutput`, `TaskStop`, `KillShell` and `BashOutput`, which
Jarvis's own agents replace, and, without write folders, `Write`, `Edit`, `Bash` and
`NotebookEdit`. `allowed_tools` holds `Read`, `Glob`, `Grep`, `ToolSearch`, `Skill` and the MCP
names; the permission classifier judges every other call, `FolderPolicyHook` bounds the file
tools and the deny settings apply. `safe` mode and every other role keep their listed tools.
`ResponderSession` passes the read tools alone as `tools`.

**Why:** System 1 reaches `WebFetch`, `SendMessage`, `Bash` and the rest of the default set
without a per-tool list in code.

## D-505 Jarvis's agents are Claude Code sessions Jarvis opens and holds

**Status:** accepted, 2026-11-26.

**Decision:** the component `src/jarvis/agents/` (`Agents`) opens one Claude Code session per
agent as role `agent` through `ClaudeGateway`, on the model and effort `agent_start` names, in
Jarvis's root, with the system prompt `config/prompts/agent.md` (which includes
`decision_making.md`), the Facts and Standing preferences sections of `data/memory/MEMORY.md`,
the owner's skills listing and the brief. The session persists its transcript (`resume` reopens
it under its own id), holds the Claude Code default tools at `permission_mode="auto"` (the write
tools when `ClientFactory` receives write roots), the owner's plugins, and the `jarvis` server:
the Mac tools without the names in `SEND_TOOLS`, plus `escalate`. A `PreToolUse` hook
(`ToolFence`, `fenced_tools`) denies the `SEND_TOOLS` names under every server. The agents'
records (id, name, task, model, effort, status, session id, timestamps, conversation id, report,
questions, error) live in `data/agents/agents.json`, written at every change; a reload brings
live agents back `stopped`, and `Agents.resume` reopens them from their session ids. Entries live
in memory and are rebuilt from the session's jsonl (`get_session_messages`) when a view opens.
`Agents` publishes `AgentChanged`, `AgentFinished` and `AgentAsked`; each `Agent` publishes
`AgentOutput`. `escalate(question, blocking, default)` records the question; a blocking call
waits on a future that `agent_answer` resolves and `stop`, `delete` and `close` resolve with
"The task was stopped"; an answer that finds no waiter reaches the agent as a message from
Jarvis, which reopens a stopped agent. At most `agents.max_running` agents start or run at once.
System 1's tools are `agent_start`, `agent_list`, `agent_read`, `agent_message`, `agent_answer`,
`agent_interrupt`, `agent_stop`, `agent_resume` and `agent_delete`.

**Why:** an agent's reports, questions and conversation live in Jarvis's process and on disk, so
they outlast System 1's rewinds, handovers and reloads; decisions sit with whoever holds the
knowledge. Measured on this machine (2026-11-26): one agent process holds about 210 MiB resident
(logged at each open).

## D-506 System 1 holds Jarvis's agents in place of the CLI `Agent` tool

**Status:** accepted, 2026-11-26.

**Decision:** System 1's session holds the nine `agent_*` tools and no `Agent` tool; the
`SubagentFinished` event, the aside handling of subagent turns in `Responder` and
`ResponderSession`, and the rewind's background condition are removed. `AgentFinished` and
`AgentAsked` become `agent` proposals in the proposal queue (injection kind `agent`, signal line
`[Agent <name>]`, expiry one day) and reach System 1 through `inject()`. `Agents.unsettled()`
returns the stored reports and open questions of agents active in the last seven days, and the app
publishes them at start; the delivery ledger refuses the ones System 1 already received. An agent
whose query ended closes its process and holds status `idle`; `agent_message` or `resume` reopens
it from its session id (D-505, decision 23). `Agents` receives the brain's write roots, so an
agent writes in Jarvis's root under `claude.permissions: auto` and reads only under `safe`.
`MindActivity.agents` carries the running agent count.

**Why:** an agent's report and questions live in Jarvis's process and on disk, so a rewind, a
handover, a reload or a restart leaves them waiting for System 1.

## D-507 Agents are research helpers

**Status:** accepted, 2026-11-26. Amends D-505 and D-506.

**Decision:** an agent finds, reads, runs and reports; `agent.md` states that its work leaves
every file as it found it. Every agent runs on `agents.model` (Sonnet) at `agents.effort`
(medium); `agent_start` takes `task` and `name`. `agents.max_running` is 2. The session's
built-in tools are Read, Glob, Grep, WebSearch, WebFetch, Bash, Skill and ToolSearch; `Write`,
`Edit`, `NotebookEdit`, `Agent`, `Task` and the background-task tools are disallowed, so an agent
starts no subagents and `AgentView` draws no nested entries (`AgentEntry.parent` is gone). The
`jarvis` server holds the tools in `JARVIS_TOOLS` (`agent_opener.py`: Safari browsing and
reading, Mail, Calendar, Reminders, Books and WhatsApp chat lookups) and `escalate`; the
`SEND_TOOLS` fence stays. `Agents` receives no write roots under any `claude.permissions`
setting. System 1 does small changes itself and sends larger builds to the owner's Claude Code
sessions through the session tools. Stored records with the earlier fields load.

**Why:** collaboration keeps the owner in control of changes; a future Jarvis CLI carries workers
with tunable effort. Two agents at a time hold the process memory (about 210 MiB each) small.

## D-508 System 1 keeps one session transcript on disk

**Status:** accepted, 2026-11-26. Amends D-492.

**Decision:** each `ResponderSession` takes a UUID at construction and opens its CLI process with
`--session-id` (a fork under `--fork-session` carries its own), so its transcript is
`<config dir>/projects/<sanitized cwd>/<session id>.jsonl`. `SessionFiles` (`sdk/session_files.py`)
deletes a session's file and sibling folder by id inside the project folder of System 1's own
cwd, and logs one INFO line per deletion. `ResponderSession.discard()` closes the session and
deletes its transcript. The transcript goes when a fork switch retires the old session, when a
fork is discarded, when the 500k handover replaces a session (after the summary pass) or a failed
attempt closes its candidate, when a conversation end rotates the session, and after a usage-limit
drop. `Responder.start` clears every transcript in the project folder before the first session
opens. `Responder.close` closes the live session and keeps its transcript; the app deletes it
through `delete_transcripts()` after the conversation end has run the handover summary and the
memory pass. `Agents.delete` deletes the deleted agent's transcript by its session id in the
agents' project folder; a stopped or idle agent keeps its transcript for `resume`. The turn log
and memory hold what lasts; the summary pass, the memory pass and the start catch-up read turn
lines and open fresh sessions, and nothing else reads System 1's transcripts.

## D-509 Round 13 verification fixes

**Status:** accepted, 2026-11-26. Amends D-501, D-502, D-504, D-505, D-506, D-507 and D-508.

**Decision:**
- An agent session opens with replay. `Agent` owes the prompts it sent while a turn runs until
  their echoes arrive (the `SdkSession.append` rule, `holds`); a turn's result with nothing owed
  ends the turn, the process closes and the status is `idle`. A message sent while the agent
  starts waits for the open and then goes in. (D-505)
- `Agents.snapshot()` and `agent_list` return every agent not deleted, newest first. (D-505)
- `safari_js` leaves `JARVIS_TOOLS`. (D-507)
- `config/prompts/responder.md` states that a reload stops working agents, which resume with
  `agent_resume`, and that handovers leave them running. `Agents.load()` records each agent it
  sets from live to `stopped`; `unsettled()` returns an `AgentStopped` event for each, which
  `ProposalQueue.from_agent_stopped` turns into an `[Agent <name>]` line under the source ref
  `agent-stopped@<id>:<stopped_ts>`; the delivery ledger refuses a repeat. (D-505)
- The transcript line of a relaunch reads "resumes" and of a first start "starts". The sender tag
  of `AgentHistory` reads the configured assistant name. (D-505)
- A retired System 1 session's transcript stays until a query starts on a session whose `point`
  names its own session id (`ResponderSession.owns_point`); a second rewind after a fork switch
  finds its anchor. (D-508)
- Every session sets `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`; `CLI_TASK_TOOLS` (`Agent`,
  `TaskOutput`, `TaskStop`, `KillShell`, `BashOutput`, `Monitor`, `ScheduleWakeup`,
  `CronCreate`, `CronDelete`, `CronList`) lists the tools disallowed where the session runs in
  auto mode. `SdkSession.aside()`, `TaskEnded` and `InjectedReply` leave. (D-504, D-506)
- `Responder._hand_over_floor` sends the queued pieces before the sentence count resets.
  (D-501)
- Each transcription start while Input Monitoring is missing sends the helper
  `{"tap": "request"}`; the helper rechecks the grant and recreates the tap once it exists. The
  system prompt shows once under macOS's rules. (D-502)

## D-510 The memory pass edits, runs on Haiku and skips reloads

**Status:** accepted, 2026-11-27. Amends D-498 and D-499.

**Decision:**
- A reload carries its state across the restart. `HandoverState.point` holds System 1's latest
  transcript point, `Responder.snapshot()` keeps it after `close()`, and the restarted
  responder opens its session with that point as the rewind, keeping the transcript until the
  conversation ends and deleting every other transcript of its working folder
  (`SessionFiles.clear(keep)`). `AppLifecycle._end_conversation` runs no `delete_transcripts()`
  on a reload, `Brain.close(reloading)` runs no memory pass at a reload, and `Brain.start` runs
  no catch-up after `Brain.restore`. A start without a restored state is a normal start: the
  catch-up runs in the background and the start never waits for it. `memory_file.start_timeout_s`
  leaves; `memory_file.shutdown_timeout_s` is 300, a guard against a hung connection (a full
  pass over 100 turns takes about 104 s).
- The `memory` role runs Haiku at medium effort. The pass's system prompt, written to
  `<run_dir>/memory/system_prompt.md`, holds the whole text of the owner's `landau-thinking` and
  `skill-template` skills, read from `memory_file.skills_dir`, ahead of `memory_pass.md`.
- The reply holds one `=== <path>` block per changed file. A block of operations edits
  `MEMORY.md` or an existing skill: `--- replace` (exact old text, a line `+++`, new text),
  `--- append ## <Heading>`, `--- delete` and `--- section ## <Heading>`. A block of plain text
  is a whole file, as a new skill is. `MemoryEdits` (`memory/memory_edits.py`) parses and
  applies the operations to the current text; each applies exactly once or is skipped with an
  INFO line naming it. A file the edits leave unchanged drops out of the write. Owner-skill
  protection, `instructed:`, summaries and one git commit per skill stand.
- `memory_file.max_chars` is a guard of 160000 characters (about 40k tokens). A result over the
  guard, or a Recent section over `RECENT_LINES`, is refused with a WARNING and its turns wait
  for the next run. The shorten requests and `SHORTEN_TRIES` leave the pass; `MemorySeed` keeps
  its one shorten request.

**Why:** a reload keeps the conversation going, so its turns and System 1's session continue
into the next run; Haiku with the owner's method skills reads the whole memory at a low cost per
run, and edits keep each run's output short.

## D-511 Agents as GPU cores, `show_app`

**Status:** accepted, 2026-11-27. Amends D-505 and D-507.

**Decision:**
- `agents.max_running` is 16, a guard against runaway parallelism; the responder prompt states no
  count.
- `BrainState.running_agents` lists the agents starting or running in start order, kept by
  `BrainReducer` from `AgentChanged`. The GPU block of the brain view lights one tile per running
  agent, Core 1, Core 2 and on, while the agent runs; its caption names the lit cores. The
  transcript and the agent strip show the agents' short names.
- `show_app(app)` (`mac/app_front.py`, `mac/app_front_tools.py`) brings forward the window Jarvis
  worked in: Safari raises Jarvis's own window (`SafariApp.raise_own`) and activates Safari,
  Terminal raises the window `TerminalApp` last opened or entered a line in, and Calendar,
  Reminders, Mail, WhatsApp, Pages, Keynote, Numbers, Books, Music and Notes activate with their
  front window. The tool is read-only, joins the Mac tools whenever a driven app is on and serves
  the in-process server and the stdio server alike. `JARVIS_TOOLS` is unchanged.

## D-512 The prompt tree, the resume seed and the free Recent section

**Status:** accepted, 2026-11-27. Amends D-510.

**Decision:**
- Every text a model reads states each piece of information once, in the file whose
  responsibility it is. Shared files sit high in a tree and role prompts pull them in with
  `{include: <name>}`: `jarvis.md` (who Jarvis and the owner are, and Jarvis's parts: System 1,
  the agents, the memory pass) for every role; `paradigm.md` (the line grammar and the signal
  tags, `PARADIGM.md` renamed) for System 1 and the handover summary; `decision_making.md` for
  System 1 and the agents; `memory_shape.md` (the memory file's sections and their rules) for
  the memory pass and the memory seed. The paradigm header and its common and mind parts leave
  `PromptLibrary`; the mind part lives in `responder.md`.
- A prompt speaks to its reader's own task, in its own terms. A tool description says what the
  tool does and, for the Mac tools served to other sessions through `mac_mcp`, when it is called;
  `responder.md` names a tool where the conversation shapes its use (silence, speech, the
  read-back of a send) and keeps one line naming the domains its tools cover, so tool search
  finds the deferred `jarvis` tools. The send tools keep "only after the owner has explicitly
  asked" in their descriptions; `responder.md` keeps the read-back conversation. Data lines carry
  facts: the `[Agent]` line of an agent stopped by a restart names the task alone.
- The memory pass's system prompt holds `memory_pass.md` followed by the owner's
  `landau-thinking` and `skill-template` skills. Its prompt states where each finding goes (the
  memory file's sections, the lexicon, the skills, the owner's own skills), that new lines go to
  the end of their section, that lines sharing one principle merge, and that the file stays
  concise; the message names no character figure. `memory_shape.md` carries Recent's fifteen
  lines. `MemoryFolder` checks the character guard and the section order alone, so a long Recent
  section is written.
- `SessionPrompt` keeps the summary and the carried lines its prompt holds, `HandoverState`
  carries them as `seed_summary` and `seed_lines`, and a session resumed at a reload opens with
  that seed, so the resumed transcript and its prompt hold each line once.
- The memory file's corrections section is `## Mistakes`: corrections outside every skill, which
  merge into a standing preference when they share a cause. `MemoryFolder.memory` reads the
  heading `## Corrections waiting for a skill` of an older file as `## Mistakes`.

**Why:** one place per fact keeps the prompts consistent as they change, and every pass that
writes a valid file moves on to the next turns.

## D-513 The memory pass runs on Sonnet

**Status:** accepted, 2026-11-27. Amends D-510.

**Decision:** the `memory` role runs Sonnet at medium effort (`claude.roles.memory: sonnet`).

**Why:** on the same input, Haiku invented a correction in one of three passes and pasted a task
result into a skill in another; Sonnet with three prompt lines gave the same clean result twice.

## D-514 Agents hold cores; the Tasks page shows them as cards

**Status:** accepted, 2026-11-27. Amends D-505 and D-507.

**Decision:**
- The screen has a third view, Tasks (`VIEWS = ["brain", "transcript", "tasks"]`, Ctrl-G). The
  agent strip leaves the Transcript. Tasks draws the agents with a core as cards (two columns from
  100 cells, one below) and the recent agents as clickable picker rows under them; an opened agent fills the page.
  Cards read their live line from `AgentOutput` (`AgentSummaries`), without a model call.
- `agents.max_running` (16) is the number of cores. `Agents` gives an agent the lowest free core
  at its start (`AgentRecord.core`, persisted); the agent keeps it while it runs and for
  `agents.keep_s` seconds (600) after it finishes, then it is recent (`core` None) and the core
  is free. With every core held, a start moves the finished agent idle longest to recent and
  takes its core; with every core running, the start is refused. `resume`, `message` to an idle
  agent and `answer` give a recent agent the lowest free core. The expiry runs inside `snapshot`
  and at every start and resume.
- `AgentChanged` carries `core`. Every UI-facing name of an agent is `Core N` (cards, agent view,
  tool blocks, brain captions); a recent agent shows its name. The Brain's GPU lights the tile of
  each running agent's core number.
- The Transcript keeps no agent lines. An agent shows as its `agent_start` block, headed with its
  core, whose result changes to `Core N finished`, `asks`, `stopped` or `failed`; other agent tool
  blocks name the core in their header.
- Every agent tool takes `Core N`, `N`, the name or the id. `agent_start` returns
  `Core N (id <id>) runs: <name>`; `agent_list` shows `Core N · name · status · task` for
  agents with a core and `recent · name · finished <time> ago` for recent ones.

- The Tasks page has no buttons: a click on a card or row opens the agent, keys act on the selection, one hint line names them. The agent view draws the agent's text as markdown with LaTeX formulas as Unicode (`unicodeit`, which gave `mc²`, `∑ᵢ₌₁ᴺ xᵢ`, `ℏ²`; `pylatexenc` left `^`/`_` markers; `\frac` and `\sqrt` are rewritten first).

**Why:** a core number names an agent in the way the Brain already draws it, and the keep time
bounds the cards on screen while a finished agent stays resumable from Recent.

## D-515 Every System 1 tool call records its action

**Status:** accepted, 2026-11-27. Amends D-514.

**Decision:** `ResponderSession` pairs each built-in tool call in the stream (WebSearch, WebFetch,
Bash, Read, Glob, Grep, Skill, ToolSearch, Write, Edit, NotebookEdit; the calls of System 1
itself, `agent` None) with its `ToolOutcome` by `tool_use_id` and passes name, input and result to
`Responder.record_action`. The `mcp__jarvis__` tools keep recording through the `JarvisTools`
callback, so their results read as before. `record_action` flattens and bounds every result alike.

## D-516 A message resumes an agent; selecting and opening are separate; agents work in the run folder

**Status:** accepted, 2026-11-27. Amends D-514.

**Decision:**
- `Agents.message` wakes an agent that is idle, stopped, failed or recent with the message. The
  agent takes the lowest free core; while every core runs an agent the message is kept, the record
  shows `waiting` (`waiting for a core` on its row) and the agent wakes when a core frees. The
  `resume` method, the `agent_resume` tool, the `r` key, Ctrl-E and the `Continue.` default are
  gone. The owner's typing in an agent view takes the same path. The proposal for an agent a
  restart stopped says a message continues it.
- A click selects a card or a Recent row; a double-click or Enter opens it. Ctrl-X, Ctrl-K and
  Delete (one confirmation press) act on the selection, Recent rows included. The status-column
  click on a row folds it.
- Agents run in `data/run/agents`, so their session files sit in that folder's project. The root
  `paths.wiki_dir` is an added directory and the folder-policy hook's read root. `AgentFolders`
  returns the legacy folder `paths.wiki_dir` for a session whose transcript sits only there;
  `AgentOpener`, `AgentHistory` and `delete` follow it.

**Why:** a message is the one act that continues an agent; the owner's `claude --resume` lists for
his home folder hold his own sessions only; a click that selects leaves the owner free to act on
an agent without leaving the table.

## D-517 The redesigned views; agents carry a title

**Status:** accepted, 2026-11-27. Amends D-514 and D-516.

**Decision:**
- The Brain, Transcript and Tasks views share one visual language: stepped margins, labelled turns
  in `TurnBlock`, tool lines with status marks (`tool_frame`), `terminal_text.clean` on every tool
  text, a status bar that counts `working N` and `asks N`.
- Tasks: a `TaskCard` is one slot tall (Ctrl-O doubles it) with `Core N · title` and the status on
  its top edge; the cards of odd cores fill the left column and those of even cores the right one
  from 120 cells; Recent is an inbox grouped by day with the status mark, title, finish time and
  gist. A click selects, a double-click or Enter opens, Ctrl-O expands, Ctrl-X, Ctrl-K and Delete
  act on the selection. The agent view carries `Now` and `Brief` blocks under the header.
- `agent_start` takes `title`, a few words in the owner's terms on what the agent is for.
  `AgentRecord.title` stores it and `AgentRecord.heading` returns it, or the humanised name for a
  record stored without one. Cards, Recent items, the agent view header, the transcript's
  `agent_start` line, the `agent_start` reply and `agent_list` show the heading; `name` stays the
  agent's unique handle for the agent tools.
- A turn of an agent that opens with tool calls shows its first tool line on the label's row.

**Why:** the owner approved the redesign renders; a title in the owner's terms reads faster than a
slug, and `name` keeps addressing stable.

## D-518 Selection copies to the clipboard; interruptions draw as a line

**Status:** accepted, 2026-11-27. Amends D-517.

**Decision:**
- A mouse selection in any view is copied to the macOS clipboard through `Clipboard` at
  `TextSelected` (`SelectionCopier`) and the status bar shows `copied` for a second. In the
  Transcript and the agent view the copy holds the logical text of the selected rows (`RowTexts`):
  wrapped lines join with single spaces, real breaks stay, labels, times and margins are left out.
- `AgentHistory` turns Claude Code's `[Request interrupted by user…]` messages into entries of kind
  `interrupted`; the agent view draws them as the dim line `✕ interrupted` without a speaker.
- Every hint line reads `ctrl+o fold/unfold`; a click on the Brief block folds it alone.
- The text column of the Transcript and the agent view holds up to 160 cells; the tab underline
  moves in 0.15 s (`SnapTabs`).
- UI tests wait on events and conditions (`until`, `relayout`, `wait_for_animation`).

**Why:** Terminal.app ignores OSC 52, so Textual's own copy never reaches the clipboard.

## D-520 A bundled plugin and one `jarvis init` for new installs and upgrades

**Status:** accepted, 2026-11-27. Extends `skills.owner_plugin_dir`.

**Decision:**
- `plugin/` in the repository root is a local Claude Code plugin named `jarvis`
  (`.claude-plugin/plugin.json`) with copies of `landau-thinking` and `skill-template`. Every
  session that gets plugins (System 1, agents) loads it, then the owner's optional
  `skills.owner_plugin_dir`. The "Your skills" listing names each skill `<plugin>:<skill>`, the
  plugin name being the manifest's `name` or the folder name.
- The memory pass reads `landau-thinking` and `skill-template` from the bundled plugin and writes
  learned skills to `memory_file.skills_dir` (default `~/.claude/skills`), created when missing.
- `jarvis init` is the first-install and upgrade path and a second run changes nothing: folders
  (`data/`, `backups/`, `memory/`, the skills folder), a once-only backup of the earlier database
  (sqlite backup API) and memory files to `data/backups/pre-lean-<stamp>/`, the stored owner's name
  kept, `core.md`, `MEMORY.md` seeded from the old database while it is absent, then checks of the
  models, the bundled plugin and the macOS permissions readable without a prompt (Accessibility,
  Screen Recording, Input Monitoring, Calendars, Reminders).
- A normal start whose folders, backup or seed step is pending prints one line naming
  `jarvis init`, then starts.
- `fetch-models` without names downloads `ModelFetcher.required()` (the defaults, plus `qwen` while
  `tts.engine` is `qwen`); `--list` prints each model's state, folder and repository and downloads
  nothing. The Pocket TTS weights fill the Hugging Face hub cache; the other models fill `models/`.

**Why:** a clone of `main` has to work for a new user and for an owner of an earlier Jarvis data folder
without the owner's own skills folder; the bundled copies carry the memory pass's two skills, and
the backup keeps the earlier data recoverable.

## D-521 A resumed session skips the warm-up

**Status:** accepted, 2026-11-27.

**Decision:**
- `responder.warm_at_start` sends the warm-up query when the first session is fresh; a session
  resumed from a restored point (D-510, D-512) is warm and receives none, so the warm-up never
  enters System 1's history after a reload.
- The rewind of a listening reply keeps the D-492 rules.

## D-522 One skills folder, the owner's plugin; init asks before touching CLAUDE.md

**Status:** accepted, 2026-11-27. Amends D-499 and D-520.

**Decision:**
- `memory_file.skills_dir` is removed. The memory pass writes learned skills, its `skills.json`
  ownership manifest and its git history into `<skills.owner_plugin_dir>/skills/`, the folder every
  session loads. `skills.owner_plugin_dir` defaults to `<paths.data_dir>/plugin`, so `--data-dir`
  moves it; an owner who points it at his own plugin root (a folder holding `skills/`) shares his
  skills with Jarvis. The committed `plugin/` stays Jarvis's built-in skills and the pass never
  writes there.
- `jarvis init` creates `data/plugin/skills/` and `.claude-plugin/plugin.json` named `owner` for the
  default location; a plugin root the owner set keeps its own files.
- Skills history turns on where the skills folder lies inside a git repository the owner already
  has (root at the skills folder, the plugin folder or above, and not ignored by it); every git
  command is limited to the paths under the skills folder. Jarvis creates no repository; without
  one, skills are written plainly and the log says history is off.
- `jarvis init` asks `May I add a short section to <path> so your Claude Code sessions know Jarvis
  can message them? [y/N]`. Yes adds the section once; no or an empty answer skips it. Without a
  terminal the step skips and prints `--claude-md-section`, the flag that adds the section without
  asking. A file that holds the section is reported without a question.

**Why:** one folder serves the owner's skills, the pass's writes and the sessions' loading, and
init changes a file outside the repository only with the owner's yes.

## D-523 System 1 and the agents hold the tools for work beside the owner

**Status:** accepted, 2026-11-28. Amends D-504 and D-507.

**Decision:** `ClientFactory` disallows `LONG_WORK_TOOLS` for the `responder` and `agent` roles in
both permission modes: Agent, Artifact, ArtifactComments, ArtifactData, Workflow, ReportFindings,
ListAgents, SendMessage, the background-task tools (TaskOutput, TaskStop, KillShell, BashOutput),
Monitor, ScheduleWakeup, CronCreate, CronDelete, CronList, PushNotification, RemoteTrigger,
EnterWorktree, ExitWorktree and DesignSync. `disallowed_tools` removes the tools the CLI adds on
its own, Artifact included, and the Artifact paragraph the CLI appends to the system prompt (CLI
2.1.319, measured through a local proxy, research/notes/r13_probe/). System 1 keeps Read, Glob,
Grep, Bash, Write, Edit, NotebookEdit, WebSearch, WebFetch, Skill, ToolSearch and slash commands
by mode as before. Agents receive the brain's write roots: under `claude.permissions: auto` an
agent holds Write, Edit and NotebookEdit inside Jarvis's root and deny list through the same
`FolderPolicyHook`; under `safe` it reads. The `SEND_TOOLS` fence stays. The owner's Claude Code
sessions keep their own setup; Jarvis reaches them through `SessionTools`.

**Why:** the owner is present and steers; work lands in his apps and files with him watching.
Tool definitions drop from about 55,000 to about 10,000 characters per request. The owner asked
for agents that write (2026-11-28).

## D-524 Chrome is ready when its extension is on the bridge

**Status:** accepted, 2026-11-28.

**Decision:** after a launch, `ChromeOpener.ready` waits for the native host's socket and then for
`ChromeBridge.listed`: the bundled CLI started as `--claude-in-chrome-mcp` answers
`list_connected_browsers`, and a listed browser with `isLocal` true makes Chrome ready, all within
`automation.chrome_ready_s`. The check makes no model call and the CLI holds the login; the
bridge's process carries `CLAUDE_CONFIG_DIR` from `claude.config_dir` when set. A Chrome already
running with a live socket is ready at once. The log line reads "Chrome ready in X s (socket A s,
bridge B s)". System 1's prompt has it call `list_connected_browsers` and retry once after a "not
connected" answer.

**Why:** on a cold start the socket appears before the extension registers on the bridge
(measured 2026-11-28), and the CLI's browser tools connect through the bridge.

## D-525 The prompt rework of round 13c

**Status:** accepted, 2026-11-28.

**Decision:** `core.md`, `responder.md` and `agent.md` are rewritten as reasoned prose around one
root: the owner's attention is the scarce thing. `core.md` speaks in the first person; `responder.md`
holds one rule per topic (hearing, acting while he speaks, doing the work, acting with care,
thinking, quick and long work, news from background work, later and elsewhere, speaking, a few
exchanges) with its reason; `agent.md` states how an agent works a task and where its results land.
The line `{tool_summary}` of `responder.md` carries the tool package's app lines
(`ContextAssembler`); the send policy and the `calendar_add` rule live in "Acting with care", and the
Chrome retry rule sits beside the tool search sentence. The tool summaries address System 1 as
"you" and the owner as "he". `MEMORY.md` holds what is particular to the owner. The memory pass
receives the brief (`core.md` and the rendered `responder.md`) under `# The brief`, checks each new
line against it, and lists a rule that holds for any owner as `brief: <rule>` in Proposed rules.
`Transcription._put` logs the exact typed text with `repr` at DEBUG.

**Why:** 24 owner corrections of 2026-11-25 to 2026-11-28 mapped to contradictions and duplicates
between the three prompt files and the memory file (plans/r13c_prompts/MAPPING.md). Turns logged
after 2026-11-28 are the new baseline for reading corrections; the owner's live memory file before
the rework is `data/memory/MEMORY.pre-r13c.md`.

## D-526 Jarvis's one-way tools reach the permission classifier

**Status:** accepted, 2026-11-28.

**Decision:** which Jarvis tools Claude Code's auto-mode classifier judges for System 1.

**Chosen option:** each tool set declares `JUDGED`, beside its `SUMMARY`; `MacTools.judged()`
and `SessionTools.JUDGED` make System 1's set, `JarvisTools.judged` lists it, and
`ClientFactory` leaves those names out of `allowed_tools` under `claude.permissions: auto`. Under
`safe` every Jarvis tool stays allowed. Agents keep their tools and the `SEND_TOOLS` fence. The
approval matrix:

| Act | Tools | Gate |
|---|---|---|
| Read, look, search; Jarvis's own state | every read tool, `mute`, `reload`, agents, intentions, `lexicon_correct`, `owner_name`, `off_record`, `transcribe`, `watch_session` | pre-approved |
| Bounded creates and edits, typing | adds, edits, marks, moves, playback, `type_text`, `copy_text`, `safari_fill`, `safari_upload`, `safari_open`, `safari_navigate`, iWork edits | pre-approved |
| Arbitrary code | `terminal_run`, `terminal_type`, `safari_js` | classifier |
| Mail, WhatsApp, Safari sends | `mail_send`, `mail_redirect`, `whatsapp_send`, `whatsapp_send_file`, `safari_submit`, `safari_click` | read-back with code, then classifier |
| Session messages | `message_session`, `interrupt_session` | classifier |
| Calls | `whatsapp_call` | classifier |
| Deletes | `mail_delete`, `mail_mailbox_delete`, `mail_draft_discard`, `mail_draft_delete`, `mail_settings`, `calendar_delete`, `calendar_remove`, `reminder_delete`, `reminders_list_delete`, `iwork_delete`, `music_playlist_delete`, `music_playlist_remove` | classifier, no read-back |

**Reason:** one-way acts reach the classifier, which reads the conversation and also stops a
model that replays a send's confirmation code without the owner's yes; reversible acts stay fast.
The read-back serves the sends whose words leave in the owner's name (mail, WhatsApp, Safari); a
delete the owner names runs at once. The classifier's handling of an MCP tool outside
`allowed_tools` was checked with the bundled CLI (cc_version 2.1.319) through a scripted local
proxy, no model call (research/notes/r13d_approval.md).

## D-527 Messages to the owner's Claude Code sessions go at once

**Status:** accepted, 2026-11-28.

**Decision:** how `message_session` and `interrupt_session` reach a session.

**Chosen option:** each call writes the message at once; the read-back, `OwnerTurn`,
`Confirmation`, `Responder.answering` and `sessions.approval_s` leave. `responder.md` states that
a session message goes at once and that a send runs on the owner's own words.

**Reason:** the owner's sessions are his own tools beside him; the classifier (D-526) judges each
message, and the prompt carries the rule of his words.

## D-528 Jarvis keeps what it makes in its workspace

**Status:** accepted, 2026-11-28.

**Decision:** where Jarvis's sessions write files of their own.

**Chosen option:** `<data_dir>/workspace/` (`PathsConfig.workspace_dir`), created at startup, is a
read root of System 1, the agents and the Mac tools in both modes and a write root under `auto`.
`WorkerPolicy.deny()` closes the rest of the data folder by one pattern pair per entry directly
inside it other than `workspace`, both spellings, read at each call; the settings file and
`FolderPolicyHook` take the same list. `Preflight.write_locations` lists the workspace folder.
Body facts say "I keep what I make in my workspace, ..." under `auto`.

**Reason:** Claude Code's deny rules win over allow rules and a `!` carve-out reaches no `//`
rule (permissions documentation, "Read and Edit"), so the open folder is expressed by denying its
siblings. The settings file holds the per-entry pairs and no rule for the bare data folder, which
the CLI reads as the folder and everything in it. Measured with the bundled CLI and the scripted
proxy (research/notes/r13d_approval.md): Read and a Bash write inside `workspace` pass; Read, `cat`
and a redirect into `memory` and `cat` of `jarvis.db` are denied; an entry created after the
settings file stays open to the CLI until the next session start.

## D-529 The echo canceller renews at the first reply after an audio slip

**Status:** accepted, 2026-11-28.

**Decision:** how the helper's AEC3 recovers when the audio clocks slip.

**Chosen option:** an input overflow or underflow, a DAC step or a late callback marks the
canceller stale and logs the stream's input and output latency (one INFO line per burst, and at
open). At the first played block of the next reply (non-zero playback after `GAP_S` of zeros)
with the mark set, `EchoReset` swaps in a spare canceller built off the callback, logs one INFO
line and builds the next spare; at most one swap per reply.

**Reason:** call apps slip the audio clocks (the echo lag moves from 150 ms to 170-177 ms) and
duck Jarvis's echo; the adapted canceller then removed 2 dB, a fresh one at the span start 33-36
dB in the first 0.65 s (dumps of 2026-11-28 17:23 and 18:52-18:53). A spare builds in 0.15 ms and
swaps in 0.1 us, so speech waits on nothing. The offline replay (research/notes/r13d_echo.md)
shows each swap on a span's first non-zero block and the swapped span at 33.4 dB; `GAP_S` lives
in `echo_reset.py` so the helper process imports no logging module.

## D-531 Pocket TTS heteronyms vary from run to run

**Status:** accepted, 2026-11-28.

**Decision:** whether Jarvis corrects heteronym readings of Pocket TTS.

**Chosen option:** left as it is.

**Reason:** Pocket TTS reads graphemes with no G2P and samples at temperature 0.3, so heteronyms
vary: "live today" read /laɪv/ in 22 of 24 runs and /lɪv/ in 2; "We live in Munich" /lɪv/ in 12
of 12.

## D-533 The conversation lasts as long as System 1's session

**Status:** accepted, 2026-11-29. Supersedes D-007; amends D-081, D-162 and D-508.

**Decision:** when a conversation ends.

**Chosen option:** System 1's session and the conversation live from the first touch of a run
until shutdown or the 500k handover. `Responder` publishes `SessionHandedOver` as each handover
swaps in its session, and `ConversationClock.run` ends the conversation there; shutdown ends it
through `clock.end()`; the next touch opens the next conversation. The responder keeps its
session across every conversation boundary and reads `ConversationStarted` and
`ConversationEnded` for the conversation id alone. Off the record lasts until the owner switches
back or the conversation ends at shutdown or a handover. A reload restores the conversation
whenever the reload file is at most an hour old (`reload_store.MAX_AGE_S`).

**Reason:** the summary carry-over D-007 relied on is gone, and the 500k handover bounds the
session's history; Denis's decision of 2026-11-29.

## D-534 Tool rows appear as System 1 calls the tool

**Status:** accepted, 2026-11-29.

**Decision:** when the transcript shows System 1's tool calls.

**Chosen option:** `ResponderSession` hands each main-thread `ToolCall` to `on_call` and each
`ToolOutcome` to `on_outcome`, cut or not, and closes a call still open at the stream's end as
`Interrupted`. `Responder` publishes `ToolCalled` (call id, name, JSON arguments) and
`ToolAnswered` (call id, result text, failed). `JarvisTui` draws a row with `●` at the call and
completes it with `✓` or `✕` at the answer; `ExchangeRecorded` keeps its `[Action]` lines and
the transcript draws from the two tool events alone. A `jarvis` tool whose handler raises
answers with `is_error`.

**Reason:** Denis's decision of 2026-11-29: the transcript follows the work as it happens.

## D-535 One `jarvis` command starts the clone from any folder

**Status:** accepted, 2026-11-29.

**Decision:** how the owner starts Jarvis without changing into the repository.

**Chosen option:** `jarvis install-command [--path FILE]` writes `~/.local/bin/jarvis` (the
default path), a shell script marked as the launcher that runs
`exec uv run --project <repository> jarvis "$@"`. Every start uses the clone's `.venv`,
configuration and `data/`, which Jarvis finds from its own file location, and relative arguments
such as `--config ./x.yaml` keep meaning the folder the owner typed in. A later run replaces an
earlier launcher; a file without the launcher's marker stays untouched and the command exits 1.

**Reason:** Denis's decision of 2026-11-29: `jarvis` works from any folder. A launcher script keeps
every package inside the project's `.venv`, the one place packages are installed.

## D-536 Transcription records and pastes once

**Status:** accepted, 2026-11-29; supersedes D-519.

**Decision:** how transcription turns speech into text at the cursor.

**Chosen option:** transcription is off until `ui.global_keys` binds `transcribe`; the shipped
configuration binds no key. The first press closes the listening gate and starts a `Dictation`:
`SpeechInput` sends every block that passes the half-duplex gate to it, and it streams the audio
to Parakeet. In each partial, the words up to the last `.`, `?` or `!` that another word follows
are the settled part; when it reads the same in `STABLE_PARTIALS` (2) partials in a row and ends
within the stream's timed span, its lexicon-corrected text is committed, the audio up to that
word's end is dropped and the stream starts again there. A comma commits nothing. When the audio since the last commit nears the timed span (2 s
below it), the recording cuts at the quietest stretch, queues a batch pass over the audio before it and
restarts the stream. The next press
runs one batch pass over the audio the commits left, joins the committed text and that pass's text
with single spaces, puts the whole text on the clipboard and presses Command-V once through
`TextTyper.paste`, whatever holds the focus; the text stays on the clipboard. The per-piece
pasting, the held full stop, the clipboard collection and `listen.transcribe_collect_s`, the
focus and selection checks, System 1's `transcribe` tool and the end of the mode by the owner's
name are gone. A `TranscriptionBadge` helper process shows the recording: a dark 44 x 22 point
pill with three brass dots that stretch with the microphone level, a light that runs across them
during the last pass and a settle at the paste; a non-activating panel on every Space, visible
only while a recording runs, dragged anywhere inside a screen's visible frame and remembered in
`data/badge.json`.

**Reason:** Denis's decision of 2026-11-29, after OpenWhispr: dictation without a model behind it
reads best as one paste of the finished text, and most people already run a dictation app, so
the mode is opt-in. Measured on five synthetic multi-sentence clips (`research/notes/
r13_transcription_v2.md`), two identical partials commit as early as one and leave 5 of 22
sentences for the final pass, against 10 at three. One paste of the whole text also ends the
doubled `. ` of D-530, which appeared at the boundary between two pastes.

## D-538 terminal_run opens its tab in the background

**Status:** accepted, 2026-11-30.

**Decision:** whether opening a Terminal tab brings Terminal forward.

**Chosen option:** `TerminalApp.open` runs `do script` without `activate` and reads the id of the
window that holds the tab `do script` returns. The app in front keeps the focus; on a Mac set to
prefer tabs the tab joins the front Terminal window. `show_app` brings Terminal forward when the
owner asks.

**Why:** Terminal's scripting creates no tab (`make new tab` fails with "AppleEvent handler
failed", measured 2026-11-30), and `do script` without `activate` left Finder in front while the
new tab opened (measured with Finder in front).

## D-539 A muted Jarvis wakes when the address classifier judges the sentence speaks to him

**Status:** accepted, 2026-11-30. Supersedes D-068 for the muted gate. Amended by D-542.

**Decision:** how a muted Jarvis judges a sentence that holds his name.

**Chosen option:** with `listen.wake_model: classifier` and models/address_classifier.npz present,
`NameGate` hands the words in view, each name window replaced by `[NAME]` with its trailing
punctuation, to `AddressClassifier`: a logistic head on nomic-embed-text vectors
(`classification: ` prefix) trained by tools/train_address_classifier.py on 600 generated
sentences over 20 names and 338 labelled log sentences. A probability of at least
`listen.wake_threshold` (0.5) wakes him. Without the weights, or with `wake_model: comma`, the
punctuation rule of D-068 judges. Interrupting Jarvis while he speaks is unchanged.

**Why:** a comma from Parakeet appears where the owner is not speaking to Jarvis, and goes missing
where he is. On the owner's logged sentences (grouped two-fold split) the comma rule reached
precision 0.70 and recall 0.75, the classifier 0.89 and 0.89, at 15.6 ms per sentence
(research/notes/name_classifier.md).

## D-540 Drafts grow to a unit of three sentences, then anchor

**Status:** accepted, 2026-11-30. Supersedes D-481; amends D-492 and D-501.

**Decision:** every submission of the owner's words carries `Reply.tail`, the sentences since the
anchor its query holds; the anchor is the end of the last kept submission's turn. A submission
whose tail is under `turns.unit_sentences` (3) is a draft: the next piece cuts it if it runs,
takes the fork rewound to the anchor and repeats the draft's text ahead of its own words; a
finished `<|nothing|>` draft rewinds too, a draft that ran a tool call stays. A submission at three
or more is kept and never rewound. While a kept run is going, pieces queue unseen with pending
futures, counted on their joined text: a whole unit joins the run at a tool call
(`ResponderSession.append`); the run's first text cuts it and the queue goes as one piece framed by
`[Listening]`; the run's end, `turns.queue_sentences` (6) queued sentences, the playback and the
commit send the queue. A piece after a finished kept run, or over a reply that played, goes at
once. `paradigm.md` defines `[Listening]` as the owner having kept talking while what System 1
started to say stayed unspoken. Speech still plays only from the commit.

**Why:** pieces queued against a finished reply waited for the bound or the commit (log
2026-11-30 16:30-16:31: up to 32 s after a `<|nothing|>` reply), and a queued piece resolved with an
older reply's outcome; drafts give a ready reply at every pause, anchors keep three sentences of
owner context out of the rewind, and the queue keeps System 1 silent while words wait.

## D-541 One tool sends, one tool watches

**Status:** accepted, 2026-11-30. Supersedes the arming of D-537 and of D-527.

**Decision:** how Jarvis sends to a Claude Code session and how it learns of a reply.

**Chosen option:** `message_session` and `interrupt_session` write the message and arm nothing.
`watch_session(session_id, until)` starts the session's one watch; a new watch replaces the
earlier one (mode and baseline), logs one INFO line, and a watch fires once and ends. `until` is
`reply` or `idle`. `reply` publishes when the transcript's latest report id differs from the id on
record at the watch's start and holds text, whether the session is busy (stage `reply`) or idle
(stage `both`). `idle` publishes the latest turn's final report (stage `both`) at the session's busy
to idle flip, and at once when the session is idle at the call. A closed session ends its watch
with a `done` notice. `responder.md` states that sending and watching are separate and that the
owner's preference picks the mode. `SessionTranscript` keeps `final_report` and `final_report_id`;
`jarvis_turn`, `holds_jarvis_message`, `turn_ended`, `JarvisTurn`, `arm_open_turns` and
`sessions.idle_grace_s` leave.

**Reason:** one tool does one job; the owner decides per request whether a session's next reply or
its completion is the news.

## D-542 The address classifier ships in the repository and is the only judge of an addressing name

**Status:** accepted, 2026-11-30. Amends D-539; supersedes D-068 for the muted wake and for typed
lines.

**Decision:** how Jarvis judges a sentence that holds his name, and which paths ask.

**Chosen option:** `AddressClassifier` is a logistic head (C=16, balanced classes) over the
nomic-embed-text vector (`classification: ` prefix) of the sentence's window, up to 12 words
before the first `[NAME]` and 8 after the last, joined with six punctuation indicators around
`[NAME]` (comma or sentence mark after it, sentence mark or text start before it, comma before it,
text end after it, text start before it). Its weights, `src/jarvis/audio/address_classifier.npz`
(774 coefficients and an intercept, no training text), ship in the repository and always load;
tools/train_address_classifier.py writes them. A probability of at least `listen.wake_threshold`
(0.5) counts as addressed. `NameGate` asks it for every muted name and for every typed line
during a reply (`TurnController._submit_text`). The punctuation rule, `listen.wake`,
`listen.wake_model` and the fallback without weights leave; the weights load from the source tree
alone. The path that took the turn when a partial heard while Jarvis spoke held an
addressing name ("Addressed by name in …") leaves: since 2026-11-20 it fired 6 times against 319
voice barge-ins and 56 key barge-ins, and the any-sound barge-in and the interrupt key cover it.

**Why:** on the owner's own speech (1200 labelled sentences: 338 logged muted-gate sentences and
862 name sentences from the turn log; grouped five-fold cross-validation over three shuffles,
generated sentences in every training fold) the punctuation rule reached F1 0.71 on the logged
sentences and 0.92 on all, the embedding head alone 0.87 and 0.95, and the shipped head 0.92
(precision 0.90, recall 0.93) and 0.97. One judgement costs 9 to 25 ms on an M1 Pro on the
embedder Jarvis already loads (research/notes/name_classifier.md).

## D-543 The cue never trains the echo canceller

**Status:** accepted, 2026-12-01.

**Decision:** the reference the canceller receives for a block that holds a cue sample.

**Chosen option:** `AudioPlayer` reports through the callback's `time_info.cue` that a block holds
cue samples; `DuplexAudio._pump` writes one flag byte per played sample to a fourth shared ring,
`cue`; `DuplexChild` and `TwoStreamChild` read it and hand the canceller a zero reference for a
flagged block while the speaker plays the cue. The cue's echo stays in the cleaned audio, and its
VAD peak is 0.29 against `vad_start` 0.7.

**Why:** the cue is a pure tone; an AEC3 that adapts to it opens the next reply with a poorly
fitted filter. Replay of the day's echo dumps: the first span after a cue removed 4.2 dB live and
removes 41 dB with the cue kept out of the reference; the median over all 99 dumps is unchanged or
better. Undoing the change is a git revert.

## D-544 The always-loaded tools carry the SDK's alwaysLoad flag

**Status:** accepted, 2026-12-02.

**Decision:** `responder.always_loaded` names the `jarvis` tools whose schemas load with every
System 1 session; the rest of the tools load through `ToolSearch`.

**Chosen option:** `JarvisTools.server()` sets `_meta["anthropic/alwaysLoad"] = True` on the `Tool`
objects the SDK built for the listed names. It reads them from the server's `tools/list` handler
(`instance._request_handlers["tools/list"]`), since the SDK exposes no public route to `_meta` for
an in-process tool. A listed name served by no tool in the run is logged at DEBUG and skipped, so
a switch that removes a tool (`mute` without a listening port, the Safari tools with Safari off)
leaves the shipped list valid. The shipped list is `mute`, `chime`, `lexicon_correct`, `hold_intention`, `drop_intention` and the 14 `safari_*` tools.

**Why:** these tools load with every session, so System 1 calls them without a `ToolSearch` round
trip. The reach pins SDK 0.2.179 in
`tests/brain/test_jarvis_tools.py`; an SDK upgrade fails that test.

## D-545 The defaults and the owner's memory are two named sections of the prompt

**Status:** accepted, 2026-12-04.

**Decision:** System 1's system prompt is assembled from named sections in a fixed order. Each
section opens with a heading that names it, so any part can refer to another by name. The order is
`# Your brief` (`responder.md` with its includes, then the screen paragraph with `automation.screen`),
`# Your character` (the preset essay), `# How you speak and act by default` (the shipped
`config/presets/<preset>.preferences.md`, whole), `# What you remember about <owner>` (MEMORY.md
whole, opening with "Your memory refines the default preferences above and decides wherever they
differ."), then `## My body`, `## Where I live`, `## Your skills` and, for a handover, `## This
conversation so far`. Each section is left out while its file is empty.

**Chosen option:** `StandingSections` (`personality/standing_sections.py`) returns the defaults
section and the memory section as one text, read on each call. `CoreLayers`, `ContextAssembler` and
`AgentPrompt` take it. The agents' prompt holds the same two sections with the same headings and
sentence after `agent.md`. The memory pass reads the defaults under `# How you speak and act by
default`. `responder.md` names both sections in its closing section: the defaults give the shipped
manner for each scope, and the Standing preferences of the memory refine it.

**Why:** each part of the prompt has a name, so a line can refer to another part by its heading,
and the owner's memory stands whole beside the defaults, with its opening sentence setting which
one decides where they differ.

## D-546 The memory pass reads the earliest turns and the exchange summaries, and keeps wishes in a problem file

**Chosen option:** `MemoryPass` reads `TurnLog.earliest_after(last_ts, max_turns)` with
`max_turns` 2000, the earliest kept turns after `memory_pass.last_ts`, so a capped run leaves the
rest for the next run. Each turn line is followed by the summaries of `ExchangeLog.between` stamped
before the next turn, as `(<name>'s tools: <summary>)`. The message carries three fixed texts that
the pass reads and builds on: `# The character` (the preset's essay through `CoreCharacter`, as
System 1 receives it), `# The responder brief` (`responder.md` with its includes resolved and its
`{tool_summary}` line dropped) and `# How you speak and act by default` (the shipped preset, read through
`default_preferences_path`). A lesson that a fixed text already states is written as a reference
to that text by its words or its scope; a lesson that contradicts one is written as the owner's
current preference and ends with `[Overrides: <scope or quoted words>]`. Each run logs the count
of `[Overrides:` lines in the memory file after its write at DEBUG as `overrides=`. Standing
preferences and mistakes take the lesson shape: scope, principle, reason, example, weight. A
`=== problems.md` reply block appends its entries to `problems.md`, the file of capability wishes
and shipped defects.

**Why:** the earliest turns keep every capped run's span contiguous, and the default preferences
join the message, so the pass sees the owner's lines beside the defaults and aligns scopes to them.
`TurnLog.after` keeps the latest turns for `MemorySeed`, which seeds a memory file from the most
recent conversation.

## D-547 Logging: a health log and a debug record

**Chosen option:** Jarvis writes two files in `data/logs/`, each created with mode `0o600` in a folder with mode `0o700`. `jarvis.log` is the health log at INFO. `debug.log` is the debug record at DEBUG and exists when `logging.debug` is on; `config/jarvis.yaml` ships it `false`, and the owner's `config/local.yaml` sets it `true`. `LogSetup` adds both sinks with `enqueue=True` and `diagnose=False`, and it replaces the level setting of D-103.

INFO is health: a line is INFO when it answers whether Jarvis runs correctly, and it fires a few times per run or per heartbeat. The INFO calls under `src/` are fixed by `tests/test_log_levels.py`. WARNING and ERROR mark faults the owner may notice. A recurring routine condition logs at DEBUG. The `Health:` line carries the uptime, turn and reply counts, agents, resident memory, loop lag, the audio mode, the mind, the voice and the usage state, every `logging.heartbeat_min` (15) minutes.

The debug record carries identifiers, counts, names, states, the thresholds with the values compared against them, timings, and each tool's name, outcome and duration. The bus writes each event as `Event: type=<class>` followed by its scalar fields and its string fields named `*_id`, `id`, `name`, `state`, `kind`, `mode`, `reason`, `role`, `label`, `phase` or `outcome`. Message bodies reach no log file: model text, tool arguments and results, memory text and conversation text are kept in the turn log, `TurnLog`. The text a log line holds is the transcript that speech recognition returns, in the audio and speech-to-text lines. Each string value is written repr-quoted.

Each file rotates at `logging.file_mb` (50 MB) or when the local date changes. A rotated file takes the name `<sink>.<creation time>.log`. The raw logs `native.log` and `stalls.log` over `file_mb` get a date stamp at start. `LogRetention` runs at start and at each rotation over `data/logs/`: it deletes each file whose last write is older than `logging.keep_days` (14), then the oldest files while the folder exceeds `logging.max_total_mb` (2048). The live files `jarvis.log`, `debug.log` and `native.log` stay under the sweep. Helper stderr lines of the audio and hotkey helpers are DEBUG lines in `debug.log`, tagged `helper=` and `pid=`; `audio.log` and `hotkeys.log` age out through retention.

The estimated volume with debug on is 50,000 to 80,000 lines, 10 to 20 MB per day, and 150 to 300 MB per fortnight, within the budget. The estimate is unmeasured; the first live run measures the bytes per turn.

**Why:** The health log stays short enough to read in a minute. The debug record joins to the turn log and to the sessions and agents by the `run=`, `conv=`, `turn=`, `utt=`, `gen=`, `session=` and `agent=` ids and by time.

## D-548 A preset is a name; its files load directly

**Status:** accepted, 2026-12-02.

**Decision:** a character preset is a name in `config/jarvis.yaml` under `personality.preset`, `jarvis` by default. The two files of the preset load directly from `config/presets/`: `<preset>.md` holds the character, its front matter the aliases of the assistant's name and its body the essay below the title line; `<preset>.preferences.md` holds the default standing preferences. `jarvis init` writes no file from the preset; its steps are the folders, the models, the bundled plugin and the macOS permissions. Code reads the preset from `config/presets/` only, and Preflight checks that the preset file exists.

**Chosen option:** `preset_path(config_dir, preset)` and `default_preferences_path(config_dir, preset)` in `personality/preset.py` return the two files. `CoreCharacter` reads the preset file on each call through `Preset`, which parses the front matter and returns the essay. `MergedMemory` receives the preferences path from the caller.

**Why:** the essay has one source, so an edit to the preset reaches the next session without a copy step, and the name in config selects the character and its preferences together.

## D-549 `jarvis init` holds the folders, the section and the checks

**Status:** accepted, 2026-12-02.

**Decision:** `jarvis init` creates the data folders, offers the CLAUDE.md section, and reports the models, the bundled plugin and the macOS permissions. `DataFolder` holds the folder list, the manifest and `pending`. The `memory-seed` command is gone; the Brain's first start writes a missing `MEMORY.md` through `MemorySeed`.

**Why:** the one-time backup into `data/backups/pre-lean-<stamp>/` and the memory seed from the old database belonged to the move from the full Jarvis; that move is complete.

## D-550 Conversation style: three kinds of turn, read from the words and learned

**Status:** accepted, 2026-12-03.

**Decision:** the character essay grows a section on reasoning together, in the Socratic sense: Jarvis and the owner think and learn at one table, and Jarvis contributes his own thought as well as drawing out the owner's. Each part of a turn is a task, a question or thinking aloud; a task gets the act, a question its answer first, thinking aloud a partner. Jarvis reads the kind from the owner's words and learns this owner's signals from corrections kept in memory. Brevity and depth go together: one edge case or one generating principle carries the point.

**Chosen option:** the section sits in `config/presets/jarvis.md` after "I am warm with everyone". `config/presets/jarvis.preferences.md` gains eleven lines for reading the turn, questions inside tasks, thinking aloud, ideas in passing, shared news, disagreement, pushing back, judgement and values, agreement, fact checks and leading within a thread, each with a right example adapted from the owner's turns. Four lines narrow their scope ("a why or a request to go deeper", "answering a question", "replying", "corrected on how you work, speak or read his turns"). The joke line leaves its counts to context. A fact is checked when it is stated as known or when a decision or argument rests on it; a fact passing in small talk is judgement. `config/prompts/responder.md` points thinking aloud to the Standing preferences.

**Why:** each kind of turn wants a different reply, the words carry the kind, and each house signals it its own way.

## D-551 Mail drafts: open, add text, close saved or unsaved, list, delete by id

**Status:** accepted, 2026-12-03.

**Decision:** the draft tools are six: `mail_draft_open` opens a new message, a reply or a forward in a Mail window in front; `mail_draft_text` pastes text at the caret of any open draft through the typer, the one path every draft takes; `mail_draft_save` saves an open draft in Drafts and closes its window, answering the saved copy's `id:`; `mail_draft_discard` closes an open draft unsaved and deletes a named saved copy with it; `mail_drafts` lists the open drafts and the saved drafts; `mail_draft_delete` deletes one saved draft by its message id. An open draft is addressed by its `draft:` position in Mail's list and its subject, which the script checks before it acts. `mail_send` sends only an open draft, chosen by its `draft` number and `subject` from the `mail_drafts` listing, after the read-back and the owner's yes. A new email is sent by opening a draft, adding its text and sending that draft; `mail_send` takes no recipients, body, sender, signature or attachments. A draft's body is never set through scripted `content`; open creates the message empty and add text writes it.

**Chosen option:** the open-draft position addresses the draft because Mail reports id 0 for every outgoing message, so `byId` cannot find one. Saved drafts keep their Drafts message id, which Mail reports. The former `mail_compose`, `mail_discard` and draft editing are removed. Sending stays on the `mail_send` read-back and approval.

**Why:** the owner opens a draft, writes into it and closes it saved or unsaved; each tool does one of those acts, and every id comes from `mail_drafts`, so no tool guesses which draft is meant.

## D-552 Mail mailboxes read like a file; threads from headers

**Status:** accepted, 2026-12-03.

**Decision:** `mail_mailboxes` gives each mailbox's name with its unread count: the All mailboxes (All Inboxes, All Sent, All Junk, All Bins, All Drafts), On My Mac, and each account's mailboxes. `mail_list` reads one mailbox newest first, `n` at most 200 and `offset` from the newest, with `unread_only` and `flagged_only`. `MailLister` reads the ids and dates of the mailbox in bulk, sorts them by date in the script, and reads the messages of each page by byId; the total is the count of ids. The reply opens with the range and the total, as in `messages 1-20 of 14,479`. `mail_read` locates a message by byId through a map that each listing fills with the account and mailbox of every message it lists; an id missing from the map is read from All Inboxes. `mail_thread` takes its candidates from the message's own account's inbox and sent mailbox, the newest 50 whose subject, without `Re:` and `Fwd:` prefixes, equals the message's; their headers are read by byId, and a candidate whose read fails is counted and skipped. A message on On My Mac uses All Inboxes and All Sent. The thread holds each message linked to the root through Message-ID, In-Reply-To and References, oldest first. A reply under another subject stays out of the candidates.

**Why:** the owner browses a mailbox as a list, newest first, a page at a time. A bulk id and date read covers the 14,479 messages of All Inboxes, and per-message reads run only for the page shown. The header links are the only link the messages carry.

**Measured on 2026-12-03:** `mail_mailboxes` 1.2 s, `mail_list` 5–7 s on All Inboxes, `mail_read` 0.8 s, `mail_thread` 5 s.

## D-553 Mail sends only a listed draft

**Status:** accepted, 2026-12-03.

**Decision:** `mail_send` sends one open draft, named by its `draft` number and subject from `mail_drafts`, after its full read-back and the owner's yes. A new email is three steps: open a draft, add text, send that draft.

**Why:** the owner reads and checks mail as he goes, and a draft is the concrete step he can watch or trust; one path keeps every body pasted, free of the leading empty line a scripted body carries (measured 2026-12-03).

## D-554 Speech groups queued sentences per engine call and pauses between paragraphs

**Status:** accepted, 2026-12-04.

**Decision:** `SpeechOutput` synthesises a reply's first sentence alone. Each later engine call takes the queued sentences of its lane up to the next paragraph break, a blank line in System 1's text, joined by spaces, and plays them as one player clause. Before the first call after a paragraph break, the player plays a silence drawn from a normal distribution with mean `speech.paragraph_pause_s` (1.0 s) and standard deviation `speech.paragraph_pause_sd_s` (0.15 s), clipped to two standard deviations around the mean. The silence is its own player segment: it belongs to no clause and counts toward no clause's played or received audio. The reply's first audio and last audio carry no silence. The grouping is in the engine-independent path, so Pocket TTS and Qwen3-TTS both take it; the Qwen grouped output is not measured. A playback cut inside a group names the group's clause. A sealed clause credits its played share of its words. An unsealed clause credits the words whose text ends within its played seconds at the engine's speaking rate, `speech.pocket_chars_per_s` (15.5 characters a second, measured 2026-12-04) or `speech.qwen_chars_per_s` (14.0 characters a second, an estimate not yet measured), so a cut 2 s into an unsealed Pocket group credits about 31 characters, rounded down to whole words. The clause's ClauseStarted fires when its words start, after the silence, and its audio length excludes the silence. The transcript keeps each sentence as written, its paragraph breaks included.

**Why:** Pocket pauses at full stops and shapes intonation across the sentences of one call (measured 2026-12-04: a pause of about 0.7 s at full stops). Its time to first audio stays at 0.15 to 0.2 s for 500 words (measured 2026-12-04), so the first sentence alone starts the reply at once and the later groups carry the prosody. The paragraph silence gives a reply its rhythm.

## D-555 Utterance dump records each utterance's audio and timing

**Status:** accepted, 2026-12-05.

**Decision:** `UtteranceDump` saves each utterance the owner speaks under `data/utterance_dumps/<YYYYMMDD-HHMMSS>-<utterance_id>/` as `audio.wav`, 16 kHz mono float, the utterance's audio from its pre-roll to its close, and `meta.json`, with the utterance id, `start_ts`, `closed_ts`, how it closed (`flush`, `close` or `abandon`), every speech start and stop edge with its timestamp, every partial transcript published for it with its published time, its `audio_end_ts` and its text, and the final text when it closed through flush or close. `SpeechInput` hands a copy of the open utterance to the dump at each of those three closes when no dictation runs; the daemon thread writes the folder, and the newest `audio.utterance_dump_keep` (500) folders are kept. `audio.utterance_dump` is off by default and on in the local config.

**Why:** turn-taking measurements need the owner's real utterances under the current architecture, with the VAD edges and the partial transcripts as the bus published them.

## D-556 The final pass leads at a pause

**Status:** accepted, 2026-12-05; the live measurement is pending.

**Decision:** At a VAD stop edge, `SpeechInput` skips `drain()` when `turn_text_only()` holds and its own state is listening: not muted, no muted name search pending, no barge-in candidate, no dictation. `turn_text_only` is `TurnController.final_carries_stop()`, true in `user_speaking` with no backchannel verdict pending. The pending sub-chunk stays in the stream and the batch final covers it. Every other state runs the drain as before.

**Why:** the drain's streaming partial queues on the single `stt` thread ahead of the batch final, and the final waits behind it. Measured 2026-12-05: "Transcript started" to "Transcript read" 0.58 s median, against 0.06 to 0.17 s for a bare final. The target is the bare final's time at the pause. The backchannel verdict reads the partial's words, and the name gate, wake and barge decisions read the streamed text, so those states keep the drain.

## D-557 The reflector keeps threads, and intentions hold by time

**Status:** accepted, 2026-12-06; the acceptance replay of the 2026-12-05 evening and Denis's text-mode test are pending.

**Decision:** The memory pass is the reflector (`Reflector`, `config/prompts/reflector.md`). Each subject of a conversation is a thread, one file under `data/memory/threads/open/` or `closed/`, whose first line is its summary. Wishes and defects are threads marked `Kind: wish` or `Kind: defect`; Problems live as threads, and `problems.md` stays on disk as it was. System 1 receives the thread index and the open clock intentions in its session prompt, under `## Threads` and `## Held for later`, and loads a thread whole with `recall_thread`. The reflector's message holds every thread and neither the index nor the intentions. `hold_intention` takes `text` and `at`; cue intentions reach no model.

**Chosen option:** The reflector's reply carries thread blocks beside the `MEMORY.md` and skill blocks. A plain-text block creates a thread and a block of `MemoryEdits` operations edits the thread of its slug and stores it in the folder of its path, so a path in the other folder moves it. `ThreadFolder` validates each thread path and slug before any write, refuses a new thread whose slug exists in either folder, and writes each file atomically. `Intentions.held` formats the open clock intentions as `<time> | <text>`.

**Why:** A cue intention reached no model: its one consumer, System 2, is absent from the lean Jarvis, and `problems.md` was written and never read. A subject that comes back revises one thread in place, and the wishes and defects sit beside the discussions they came from. One store with one edit path keeps the moving parts few.

**Assumptions:** Sonnet follows the thread block format as reliably as the `MEMORY.md` operations (unmeasured; the acceptance replay tests it). The whole thread texts fit the reflector's message for now; the run logs their count and total characters at DEBUG. The 11 open cue intentions and the 5 `problems.md` entries are converted by hand at deploy, on Denis's word for each.

## D-558 System 1 speaks through the `speak` tool and learns the fate of each line by id

**Status:** accepted, 2026-12-06; the live test is pending. Amends D-540 (a draft's speech lines rewind with the draft, and a rewound draft leaves no id) and D-554 (the paragraph pause is the drawn pause less the time the lane has been idle).

**Decision:** Every word the room hears comes from a `speak` call of System 1, one paragraph in `text`, or `repeat` with the id of an earlier line. Text outside `speak` is System 1's own and silent; `<|nothing|>` as the whole text keeps its meaning. The call's `text` is decoded as the input JSON streams in (`ToolInputDelta`, `SpeakStream`) and reaches speech as sentences tagged with the call's speech id, the last sentence ending in a paragraph break. The call's line takes the next id `S<n>` of the session in `SpeechLedger` at the call's first token, `queued` when `Room.quiet()` holds and `held` while someone speaks; the handler answers `queued as S3` or `held as S4: {owner} is speaking, so you chose to hear {owner} out first`. A queued call returns once `SpeechOutput.unplayed_s()` is under `speech.speak_queue_s` (30 s). Only a cut or held line produces a message. A playback cut marks the cut line `cut` with its played words, the lines before it `played` and the later ones `held`; a superseded listening reply leaves its queued lines `held`; a rewound draft drops its lines. The next message that carries the owner's words opens with `[Listening]` when due and then one `<task-notification>` block per cut or held line, in the CLI's shape (`task-id` the speech id, `tool-use-id` the call's id, `status` `stopped`, a `summary` with where the line stopped or that it was held and can be repeated), each delivered once. A `speak` call shows as the reply text and counts as the text of its step for the queue's boundary; `[Action]` lines, tool rows and `ToolCalled` belong to the other tools. `[Said aloud]` is the record of earlier lines, set to the played words when a cut falls. Ids rise through the process; a new session keeps the lines still queued for playback, so a reply that plays on reaches its own lines. A handler call receives the completed, unanswered line whose text or `repeat` id equals its own, and the end of a query forgets the answers it left open. A line cut while its call was still being written produces one notice that names its played words, without ids. A stop between two calls marks the finished lines `played` and holds the lines still waiting to play. `<|nothing|>` in the plain text of a reply with other plain text yields the bare token alone. `SpeechInput.abandon()` publishes `SpeechAbandoned`, which `Room` reads as the end of the owner's speech. One assistant turn over two utterances replaces both reply entries of the transcript. The fork of a rewound draft repeats every message text sent after its anchor (`Reply.since_anchor`), the draft's own last. The TUI shows Jarvis's words as an entry of the transcript from the first clause of an utterance, growing with each clause and replaced in place by the recorded turn; the live area holds the owner's partial only.

**Why:** the owner can ask what Jarvis said and where it stopped, and a line that stayed unheard (held, cut, or rewound away) is a fact in the session that System 1 reads by id. The CLI renders a `<task-notification>` in a user message as the outcome of an earlier call (measured 2026-12-06, two models, idle and mid-turn, `research/notes/speak_study_background.md`), so the notices reuse a shape the model reads. The queue cap bounds audio queued ahead of playback to 30 s, which covers up to about 10 s of System 1 thinking between two calls with margin; the value is an assumption the owner tunes. The pause after a paragraph is the drawn pause less the idle time of the lane so a paragraph that arrives late starts after the drawn pause counted from the lane's silence. `tests/sdk/test_live_speak_contract.py` (marked `sdk`) pins the CLI behaviours the design reads: the transcript stores the call and its result, input fragments arrive before the call completes, and an injected notice with the call's id reads as the outcome.

## D-559 EmbeddingGemma on MLX is the one embedding model

**Status:** accepted, 2026-12-06; Part 2 of the reflex plan builds on it.

**Decision:** One text embedding model is loaded per process: `mlx-community/embeddinggemma-300m-bf16` (EmbeddingGemma-300M, 768-d) through `mlx-embeddings` with `mlx-lm`, at the snapshot `EMBED_REVISION` in `models/`. `Embedder.embed_texts` is the only embedding path; `TurnLog` writes no `turn_vec` row, and `turn_vec` stays in the schema unwritten. fastembed and nomic-embed-text-v1.5 leave the project.

**Chosen option:** `Embedder(model_name, cache_dir)` over `mlx_embeddings.load`; the model's output `text_embeds` is unit-length, so the embedder returns it unchanged. The address classifier uses the `CLASSIFICATION` prefix (`task: classification | query: `) and `C=64` with balanced classes.

**Basis:** Step 1 of the reflex plan measured the load on a worker thread at 1.20 s and embeddings from the event-loop thread at 8.5 / 9.8 / 18.5 ms for 4 / 25 / 120 words. `mlx-embeddings` loads the Gemma weights only with `mlx-lm` present. The address classifier, trained on the owner's 1,200 labelled sentences and 1,181 generated ones, scores on the shipped head (mean F1, log / all): nomic 0.916 / 0.974 at C=16; EmbeddingGemma 0.913 / 0.977 at C=64.

## D-560 The reflex: a content-free opener that plays first when the turn commits

**Status:** accepted, 2026-12-06; the acceptance run and Denis's live test are pending. Amends D-540 (a draft's opener line rewinds with the draft) and D-558 (an opener is a `speak` line of the session that the model did not write).

**Decision:** At the pause that sends the owner's words to System 1 (`turns.start_silence_s`), a softmax head on the EmbeddingGemma vector of the owner's words since the anchor picks one of nine classes (greeting, presence, task_ack, understood, thinking, thanks_received, goodbye, good_night, silence). A class other than `silence` whose probability reaches `reflex.threshold` draws a phrase from `config/presets/<preset>.reflex.yaml` (greetings by time of day, with and without the owner's name). The phrase is the first line of System 1's reply: the session holds it as a `speak` call answered `queued as S<n>` (a `queued` ledger line), and System 1's turn starts behind it. Nothing of a reply plays before `turns.commit_silence_s` (1.0 s) of silence after the owner's last word; at the commit the opener plays first, from a clip rendered at startup, then System 1's lines. Speech inside that second rewinds the draft, opener included. At most one opener plays per reply: once an opener's audio plays the reflex stays off until that reply ends or is interrupted. `reflex.enabled` switches it.

**Chosen option:** The injection plumbing of `research/notes/reflex_injection_test.md` 1d, in `SdkSession.ask(prompt, injected)`: the owner line as a user message with `shouldQuery: false`; the CLI's zero-turn `ResultMessage` (metered, not yielded); then the assistant `speak` tool_use (carrying the session's model name, which the SDK's message parser requires of the echo) and the user tool_result. The CLI's echo of the injected call is skipped by its id. The opener is a `SpeechLedger.inject` line: `queued`, with its text, outside the handlers' ready list. The opener's unit reaches the reply with the query's first message, after the CLI accepted the query and the injected lines; an interrupt before the acknowledgement ends the `ask()` with nothing written; the session's rewind point skips the CLI's echo of the injected call. Typed lines run no reflex. The reflex's DEBUG line carries the utterance id and the judged text for retraining. The commit floor is one rule in `UtteranceTracker.advance`, so it applies to every reply. `SpeechOutput.keep` renders each phrase once into a clip that a group of that text plays; `AppLifecycle` renders the clips as a background task right after startup.

**Why:** the owner hears a fitting first sound about one second after he stops, System 1 continues behind it without repeating it (the transcript order user, assistant `speak`, user result makes the opener System 1's own line; 0 repeats in 88 fitting runs), and the replies that need thought lose nothing. The classes come from the first sentences of System 1's own replies since 2026-11-26 (`research/notes/reflex_study_classes.md`); short answers stay with System 1.

**Assumptions:** The injection plumbing relies on the CLI's `shouldQuery` field and its zero-turn acknowledgement, undocumented in CLI 2.1.337; `tests/sdk/test_live_reflex_injection.py` fails the day either changes. `reflex.threshold` 0.94 comes from the held-out report of `tools/train_reflex.py --labels` (the lowest threshold with false openers on held-out silence under 5%: 4.7% of 870 turns); the weights are fit on 1,102 owner turns labelled by Sonnet from the class definitions (`research/notes/reflex_relabel.md`) and 694 invented sentences (`tools/reflex_examples.py`, free of the owner's sentences and of names from his turns). Held-out macro recall over the eight opener classes is 0.44; `task_ack`, `understood` and `thinking` recall stays low (0.31, 0.17, 0.14), and 95% of unfinished drafts judge as silence. The clips render once at startup with the owner's name known then.

## D-561 The echo reference is the played block less the cue; the reflex's phrases address the owner as "sir"

**Status:** accepted, 2026-12-16; Part A of the reflex round 2 plan. Amends D-543 (a cue block reaches the canceller with a zero reference) and D-560 (the phrases and their `{owner}` placeholder).

**Decision:** The cue ring of the audio helper carries the float32 samples the player mixes into each block, zeros where no cue plays. The helper's reference for a block is the played samples less those cue samples; the canceller's far end and the block `EchoReset` judges are that reference. A block that holds only a cue gives zeros, and a block with speech keeps the speech as its reference. The reflex's phrases are written with "sir" in place of `{owner}`; `Reflex` no longer takes the owner. An utterance of more than `reflex.long_words` (40) words draws the `long` phrase of its class where the class has one. The preset's keys are the nine head classes, each holding the phrases of its class in the reflex table.

**Chosen option:** The cue samples travel with the played samples through the rings, so the reference is computed where the played block is. `AudioPlayer` reports the mixed samples through `time_info.cue` in the same callback that writes the block.

**Why:** A cue mixed into a block that also carries speech made the canceller treat the whole block as a cue, so the speech's echo reached the canceller with no reference. Every phrase carries the owner's form of address in its text, so the placeholder has no work left.

**Not in Part A:** The bare-vocative rule ("Jarvis." alone while listening, woken by name) is not built: a muted "Jarvis, you there?" gets the wake chime and its presence phrase, and speech within the commit floor rewinds the opener. The phrases of the other table classes wait for the head that emits them (Part B).

## D-563 Every submission is a draft of the whole utterance; tool calls wait for the commit

**Status:** accepted, 2026-12-16; Part C of the reflex round 2 plan; Denis's live test is pending. Supersedes D-540 where it keeps a submission at `turns.unit_sentences` and queues later pieces (`turns.unit_sentences`, `turns.queue_sentences`, `Reply.tail`, `Reply.acted`, the `_queued` list with its joins at a tool call, at the reply's text, at the reply's end, at the playback and at the commit, `ResponderSession.append`, `on_text`); keeps D-540's draft, anchor and `[Listening]` definitions. Amends D-558 (a held line's notice carries the line's first words; every speak line's text is logged with its id) and D-560 (the reflex judges the whole utterance).

**Decision:** Every submission of the owner's words before the commit is a draft. A piece cuts the draft that writes and takes the fork of the session rewound to the anchor, the end of the last committed turn; the fork's first message holds the whole utterance since the anchor, so the session receives an utterance of any number of pieces as one message. `Reply.since` holds the whole utterance so far and the reflex judges it. `Responder._rewinds` holds while the reply is listening, streaming, anchored, unreleased and unplayed. A tool call of System 1 other than `speak` and `ToolSearch` waits at a `PreToolUse` hook (`CommitGateHook`, installed by `ClientFactory` for the responder through `gate`) for the verdict of its reply: `Reply.decide(True)` when `mind()` releases the reply, `decide(False)` when a later piece or a cut replaces it; the hook answers `{}` on True and a deny with the reason "The owner kept talking; this turn was replaced." on False. A reply that starts `live` (a typed turn, an injection) is decided True. A decided reply keeps its verdict through `yield_floor`: a tool call after the commit runs. The hook's matcher timeout is `COMMIT_WAIT_S` (600 s). After the commit, speech over a released reply takes the `yield_floor` path: the opener and every line that played or stopped reach the session as notices, the owner's words before them, the opener, and his words after them arrive in spoken order. The notice of a held line reads `Speech S3 held, it began "<first eight words>": you chose to hear Denis out first; repeat S3 when it still fits`. `ResponderSession` logs `Speech text: session= line= text=` at DEBUG when a call completes and when an opener is injected, and `Speech text: session= line= cut text=` when a query ends with a speak call still being written. A piece that supersedes a draft that never reached the session (its query still waiting for the lock or the connection) sends the whole utterance since the draft (`Reply.since`) in its own query, and `[Listening]` follows only a draft that had started to write. A superseded draft's reflex opener line that never played leaves the ledger with no held notice.

**Why:** D-540's reasons, weighed. (1) Pieces queued against a finished reply waited for the bound or the commit (up to 32 s after a `<|nothing|>` reply, log 2026-11-30 16:30-16:31) and a queued piece resolved with an older reply's outcome: the queue leaves, so the wait and the stale outcome leave with it. (2) Drafts give a ready reply at every pause: every submission is a draft and every pause keeps its ready reply. (3) Anchors keep three sentences of owner context out of the rewind: the fork reopens at 0.34 s plus 0.1 to 0.7 s on the first token, paid while the owner still speaks (`research/notes/r12_rewind.md`), and resending the whole utterance at each pause sent 11,652 to 30,840 words over the owner's five longest monologues (36 to 53 pauses each), about 15k to 41k uncached tokens on the subscription; Denis accepts that cost for a reply that answers the whole utterance. (4) The queue kept System 1 silent while words waited: speech plays only from the commit and draft lines open `held`, so System 1 is silent in the same way. The keep path ran tool calls during the owner's speech (D-483); a tool call that acts in the world before the commit cannot be taken back, and a held call can, so every call waits (`research/notes/held_lines_study.md`: a 187-word utterance on 2026-12-11 left twelve held lines in one turn, six dropped at fork switches). The notice of a held line carried the id only, and the speak lines' text left no record in the log.

**Assumptions:** The 600 s hook timeout is an assumption: the wait ends at the next pause or the commit, and a 75 s wait passed in a live check (`tests/sdk/test_live_commit_gate.py` pins hold and deny against the CLI). The notice names eight words (`HELD_WORDS`), an assumption Denis tunes. `ClientFactory` hands the commit gate to `ChromeHook`, whose call waits for the gate first and runs `ready()` (which opens Chrome) only for a call the gate passes; PreToolUse hooks run beside each other, so the order lives in one hook. A browser call held at the gate opens nothing, and a denied one never opens Chrome. A reply that reaches a tool call first, with no speech waiting, still commits at the floor and `UtteranceTracker.advance` still interrupts a committed reply with no speech waiting; System 1's first call is `speak` by its prompt.

## D-564 The reflex is a speak gate and a class head; a family fallback plays when the class is unsure

**Status:** accepted, 2026-12-16; Part B amendment 12 of the reflex v2 plan. Supersedes the head shape of D-562 and the single `reflex.threshold` of D-560 and D-562.

**Decision:** The reflex reads one embedding of the window of the owner's words (the first 175 and the last 175 words, the whole text at 350 words or fewer) and runs two linear heads on it. The gate is binary, speak against silence, and fires at `reflex.gate_threshold`. The class head covers every class of the preset, with presence_check and vocative merged into presence_check. Its probabilities over the speaking classes are renormalised; the top class plays its phrase when its probability reaches `reflex.class_threshold` (0.4), and below it the fallback phrase of the speaking family with the highest summed probability plays. Each class of `config/presets/jarvis.reflex.yaml` carries a `family` (done, now, wait or silence), and the file holds one fallback phrase per family. `reflex.long_words` is 30. `ReflexHead` is a linear softmax; the hidden layer and the length input of D-562 are removed.

**Chosen option:** `tools/train_reflex.py` fits both heads with class-balanced logistic regression (C = 4) on `synthetic.jsonl` and `real.jsonl` under `<data>/reflex/`, reusing `emb.npz`, and writes `src/jarvis/reflex/reflex_gate.npz` and `reflex_head.npz`. The gate threshold is the lowest value at which the gate fires on at most 5% of the real silence rows out of fold, in five folds grouped by conversation; each fold trains on the synthetic rows and four fifths of the real rows and scores the held-out fifth. The trainer prints the threshold, the false openers and the coverage, and `reflex.gate_threshold` carries the value. The preset's default line that tells System 1 to open a task with "On it" leaves `config/presets/jarvis.preferences.md`; the reflex carries the opener. `tools/build_reflex_dataset.py` and `tools/reflex_examples.py` are removed: the trainer reads the two JSON Lines files directly.

**Why:** The single 25-class threshold covers 0.28 to 0.32 of finished turns at 5% false openers on the experiment's splits; the gate covers 0.42 at 5% on validation, and the class head's fallback turns the low-probability turns into the family line most often right (`research/notes/r16_two_stage.md`).

**Assumptions:** The family of each class is the experiment's (`PROMISE` in `data/reflex/scripts/lib.py`). The fallback phrases are not rated. The out-of-fold false-opener rate is measured on the real rows (the trainer's printout); the val-to-test drift of the experiment (0.049 to 0.078 at 5%) indicates that new turns may differ. `reflex.class_threshold` 0.4 comes from the experiment's grid over the class threshold, not from cross-validation.

## D-565 The reflector keeps agreed text and closes threads by the next step; the character defends or concedes in two shapes; Mail reads the box first

**Chosen option:** Each thread holds an `## Agreed text` section with the last wording, figure or date the owner approved, verbatim. `Open questions` holds only what the owner left unsure; the reflector's own checks are done in their turn, and its own views sit under `Said`. A thread closes when its discussion ended with the next step known, when its action is done in the world, or when the next step is the owner's alone. A waiting-on item stays open until its date and closes by default on the day after. Each run reviews every open thread against today's date and changes a thread only through a turn about its subject or a change in its own state. A reply holds a timed intention through an `intentions/<thread-slug>.md` block: its first line is `due: YYYY-MM-DD HH:MM`, and code stores the rest as an open clock intention in `IntentionStore`; a thread slug holds one open intention (the kv key `memory_pass.intention.<slug>` names it), and a new block for the slug closes the earlier one as dropped. The character (`config/presets/jarvis.md`) answers a challenge in one of two shapes, holding the view with its reason or giving way with the mistake, why it was made and why the owner's version is better; a position stays until both agree it was wrong. `responder.md` holds five example replies in varied subjects, one rewritten from the owner's real turns. The Mail tool descriptions point a search for an email to the Sent mailbox or the named mailbox first, and `mail_search` serves an unknown box.

**Why:** The round-16 review found the last agreed wording lost across a thread's revisions, threads closed while their reply was still due, and agreement given without a reason (`research/notes/accumulated_week_study.md`, Pair D). The thread rules and the character state the moves the owner's corrections asked for, and the timed intention is the only path the reflector has to a time.

**Assumptions:** The reflector follows the new sections when it runs on the real model; the acceptance run on a scratch copy of the week (every untouched thread byte-identical apart from a closing) is not yet measured. The example replies are invented, so the model learns the move and not a wording.

## D-566 Reflex v3: sentence segments, the assistant's previous line and a sympathy class

**Status:** accepted, 2026-12-17; round 16, reflex v3 Parts A to B2. Supersedes the input of D-564 (one embedding of the utterance window); its gate, class head, family fallback and thresholds stand.

**Decision:** The orchestrator decided the following.
- The preset holds 25 classes; `sympathy` (family now) joins the 24 of v2.
- The previous line of the assistant is an input: `ReflexInput` renders its last 60 words, aliases of the name read as the name.
- The owner's words are the 350-word `head_tail` window split into sentence segments (G1): sentences over 40 words are cut into 25-word chunks, at most 8 segments. The vector holds the mean of the segment vectors, the vector of the last segment, the vector of the previous line (zeros when absent) and the flag `has_previous`: 2,305 values (`ReflexFeatures`). The gate and the class head stay two linear softmaxes (C = 4).
- The real rows carry half of the training weight (`real_share_weights`: class balance within the synthetic and within the real rows, then the sources scaled to 0.5 and 0.5).
- The synthetic rows are the validated generated rows plus programmatic unfinished prefixes (`tools/reflex/drafts_cut.py`: a speaking row of at least 12 words cut at a function word becomes a `silence_unfinished` row).
- `reflex.window_words` and `reflex.window` leave the config; the window is fixed inside `ReflexInput` and the weights are trained on it. `reflex.gate_threshold` is the value `python -m tools.train_reflex` prints.

**Chosen option:** G1 over the plain window (S0) and over the network heads. The experiment note (`research/notes/r16_reflex_v3_experiments.md`; out of fold over 1,781 real rows at 5% false openers, real share 0.8, dataset `v3cut`) measured coverage S0 0.661 [0.573, 0.731], G1 0.835 [0.758, 0.884], G2 (a network over the same segments, 3 seeds, 60 epochs) 0.873 [0.776, 0.927], E2 (screen, 25 epochs) 0.911 [0.769, 0.950]. Paired, G1 minus S0 is +0.174 [+0.085, +0.240]; G2 minus G1 is +0.038 [-0.008, +0.083]; E2 minus G1 is +0.076 [-0.017, +0.117]. The rule: a more complex model ships when its paired coverage gain has a lower bound above zero. G1 passes against S0, G2 and E2 fail against G1, so G1 ships.

**Why:** Coverage at a fixed false-opener rate is what the owner hears as a reply that opens at the right time; the sentence segments carry the gain, the previous line adds little to the class head (exact class 0.60 for S0 and G2). G1 names the exact class slightly less often than S0 (paired exact class among fired rows -0.040 [-0.078, -0.004]; over all speaking rows -0.034 [-0.059, -0.007]), a cost the coverage gain outweighs.

**Assumptions:** The real rows are one speaker; the weight share 0.5 is a middle value between the experiment's 0.8 (best coverage) and the synthetic held-out cost of a high share (G1 coverage on synthetic rows falls from 0.832 to 0.692 at 0.8). The shipped weights' out-of-fold figures (trainer, real share 0.5, `v3cut`): `reflex.gate_threshold` 0.761 gives false openers 0.049 and coverage 0.843; among fired speaking rows the exact class is 0.587, the right promise family 0.789 and the wrong promise 0.211.

## D-567 Reflex v3.1: MLP heads, backchannel silence, sharp labels, twins and long turns

**Status:** accepted, 2026-12-17; round 16, reflex v3.1. Supersedes the heads and the class set of D-566; its input (sentence segments capped at 8, the previous line's last 60 words) stands; `reflex.gate_threshold` moves from 0.761 to 0.928.

**Decision:** Denis's words: "Usually okay/yeah can be ignored. Usually it is parakeet generating words when non where said! Like that is a clear example of a thing to stay silent and at this point we added context ot be able to distingsuih that". The orchestrator decided the following.
- The preset holds 26 classes: `silence_backchannel` (family silence, no phrases) joins `silence_unfinished` and `silence_not_for_me`. Closing backchannels ("okay", "yeah", "mm") after a result, a finished answer, an explanation or an apology, and stray one-to-three-word fragments with nothing addressable take it; after an offer, proposal or read-back the label is `go_ahead`, after a question `statement`.
- `ReflexFeatures` holds the mean, the last and the maximum of the segment vectors, the previous line's vector and the flag: 3,073 values. Both heads are the harness's `mlp_two`: one hidden layer of 256 units with GELU, a gate unit and a class layer. `ReflexHead` reads `w1` and `b1` from the weight file when present; the numpy forward uses the exact GELU (`scipy.special.erf`) and matches torch within 1e-5. `tools/train_reflex.py` trains the net in torch (4 threads, AdamW 1e-3, weight decay 0.01, dropout 0.2, batches of 256, up to 40 epochs, early stopping on a tenth of the synthetic groups, real share 0.5) and writes each head's file with its own copy of the hidden layer.
- The training rows are `synth_sharp` (the votes of the backchannel relabel and the sharp boundary relabel of the eight confused class pairs), `synth_cut`, `synth_twins` (4,489 contrastive rows) and `synth_long` (1,500 spoken turns of 41 to 300 words) with `real_sharp`. `tools/reflex/` holds the steps (`v31_*`) and their briefs.
- The user segments keep the first 2 and the last 6 (at most 8). The 16-segment cap scored the same within noise and doubles the Gemma batch on long turns (p90 105 ms over 40 words).

**Chosen option:** `mlp_two` over the best linear head. Paired on the real rows out of fold, coverage +0.082 [+0.046, +0.126] and exact class over all speaking rows +0.009 [-0.006, +0.022] (`research/notes/r16_reflex_v31_arch.md`). The sharp labels, the twins and the long turns moved the real-row coverage inside the noise (twins -0.020 [-0.044, +0.015]; twins and long -0.015 [-0.052, +0.022]) and raised the exact class on the independent test set by 0.006 to 0.007; they stay as data of Denis's vision (turns judged by their act).

**Independent test set:** the synthetic test set (8,372 clean and 8,778 speech-to-text rows, checked for novelty against the training rows) gives exact class 0.91 over the speaking rows and coverage 0.741 clean and 0.233 on the speech-to-text copies at the real-row threshold. The copies carry 2.4 artifacts each, 3.4 times the measured rate, and a dropped final stop and a lowercase start, the marks the training data pairs with unfinished turns, hold most of the loss (`research/notes/r16_reflex_v31_stt_check.md`).

**Out-of-fold figures of the shipped weights** (trainer, real share 0.5, v3.1 rows with twins and long turns): `reflex.gate_threshold` 0.928 gives false openers 0.049 and coverage 0.880; among fired speaking rows the exact class is 0.619, the right promise family 0.819 and the wrong promise 0.181. The harness's `mlp_two` on the same rows has coverage 0.884 [0.816, 0.930] at threshold 0.888.

## D-568 The Embedder owns its worker thread

**Status:** accepted, 2026-12-17; round 16, reflex v3.1.

**Decision:** The orchestrator decided the following.
- The `Embedder` owns a one-thread executor named `embedder`. Every load and every embedding of the process runs there, one at a time.
- `await Embedder.embed(texts)` serves loop code: `Reflex.opener` and `Responder._opener` are async and the opener enters the query as before. `Embedder.embed_texts(texts)` serves synchronous callers (the address classifier, the trainer and tools): it submits to the executor and waits, and runs inline when called on the worker thread itself (the warm-up inside the load). `load_async` loads on the worker at startup; `close` stops it at shutdown.
- The address classifier and its chain (`NameGate`, `MutedNameSearch`, `SpeechInput._process`, `TurnController._submit_text`) stay synchronous: its muted path is per-block audio code on the loop, and a judgement of about 9 ms on 20-word windows costs the loop what it cost before.

**Why:** On the loop a reflex judgement stalls the loop for its whole length (loop lag p50 37 ms, max 101 ms over 200 real rows; the loop carries the Textual UI, the bus, the turn ticks and the Silero VAD per block). On a one-thread executor the loop lag stays at idle level (p50 0.7 ms) with the same judgement latency (p50 35 to 38 ms), and two MLX calls into the embedding model never overlap (`research/notes/r16_reflex_v31_loop_study.md`). After the change, the real `Reflex` awaiting the real `Embedder` (section "After the change" of that note): judgement p50 29.0 ms, loop lag during judgements p50 0.66 ms, p99 1.9 ms, max 3.6 ms; with a second MLX thread on the GPU judgement p50 119.0 ms, loop lag p99 7.8 ms, max 27.1 ms.

## D-569 New words stop a committed reply at its next step boundary; the anchor moves with each completed step

**Status:** accepted, 2026-12-17; the interrupt-after-commit plan (`plans/r16_interrupt_after_commit.md`, orchestrator amendments 1 to 3). Amends D-563 (a decided reply keeps its verdict through `yield_floor`; the anchor is the end of the last committed turn) and D-540 (a piece that arrives over a running reply). Numbered after D-568; renumber at merge when another branch took it.

**Decision:** The owner's words reach System 1 after the last completed step of the committed reply: a completed step stays in the session, an unfinished one stops, and the session's rewind point is always the end of the last completed step. The owner's sequence: sentence 1, interrupt, rewind; sentence 2, interrupt, rewind; sentence 3 commits; tool 1 runs and finishes; tool 2 starts; sentence 4 interrupts (tool 2 finishes first when it executes, and stops at once when it is being written or held); the new reply anchors after the last completed step; sentence 5 interrupts that draft and forks at the same point.
`Responder._cut` interrupts a reply whose verdict is True through `ResponderSession.interrupt_after_step(turns.step_wait_s)`, which waits for the open tool calls to answer and then interrupts; every other reply and `close()` interrupt at once. `_deliver` cuts every running reply (a `live` committed reply included, which covers typed text over a running tool). `_rewinds` requires `not committed`: a committed reply never opens or takes a fork. `mind()` calls `ResponderSession.keep_turn()` at the commit, so a committed reply that completed no step still keeps its message in the anchor. `SdkSession.point` is the end of the latest completed step: a main-thread assistant message with no tool call and some block beyond thinking, or the tool-result message that answers the last open call the session saw issued, skipping the injected opener call; messages read after `interrupt()` or `abort()` leave it; `keep_prompt()` moves it to the latest prompt echo while no step followed the echo. A typed piece is a committed turn: its reply starts decided True, so its tool calls pass the gate, and it interrupts the running reply at the step boundary as a voice piece does. The reply to any piece after the commit is a draft under D-563. `turns.step_wait_s` is 60.0.

**Measurements** (haiku, `ClaudeGateway.open`, probes of the plan; `tests/sdk/test_live_interrupt_steps.py` pins them): a complete executed call records `assistant[tool_use]`, `user[tool_result]` and the stream's `UserMessage.uuid` equals the transcript entry's uuid; an interrupt while an in-process tool executes cancels the handler (`CancelledError` 15 ms later) and the transcript holds the call, a rejected result "The user doesn't want to proceed with this tool use" and the marker `[Request interrupted by user for tool use]`; a call held at the gate is cancelled by the interrupt and its handler never runs; an interrupt between steps keeps call 1 with its real result and rejects call 2; a call still being written leaves nothing in the transcript (`research/notes/speak_study_interrupt.md`); a fork resumed at a tool-result uuid keeps the result, and one resumed at the `tool_use` message reports it missing; with `replay=True` the prompt echo carries the uuid of the transcript's prompt entry.

**Assumptions:** A1 the owner's trigger "sentence 4 arrives" is a piece sent at a pause. A2 a committed reply's call executes from its `ToolCall` event. A3 `speak` and `ToolSearch` finish well under a second, so the wait ignores `speak`. A4 a built-in tool (Bash, WebFetch) killed by the interrupt behaves as the in-process tool (unverified). A5 `turns.step_wait_s` of 60 s is a guard Denis tunes; a longer tool is cancelled and recorded as rejected. A6 the stream carries no tool-result echo of the opener's injected call, or one whose id the session skips (unverified; the live file runs no opener). A7 a committed reply with no assistant message and no tool result when the interrupt lands has its prompt echo in the stream (`replay=True`). A8 `[Listening]` keeps its meaning after a step interrupt; the transcript's marker and rejected result carry the stopped call.

## D-570 The session holds exactly what happened in the world

**Status:** accepted, 2026-12-17; the one-rule plan (`plans/r16_one_rule_turns.md`). Supersedes the held, cut, notice and `repeat` parts of D-558 (`held` and `cut` statuses, `SpeechNotice`, `Room`, `SpeechAbandoned`, the `repeat` field of `speak`), the post-commit parts of D-563 (a released reply that yields the floor and runs on) and the pause-triggered interrupt of D-569, keeping D-569's moving point and `turns.step_wait_s`. Numbered after D-569; renumber at merge when another branch took it.

**Denis, 2026-12-17:** "We should have one clear system. We no longer should have any queuing. ... if you committed and I start speaking, you rewind immediately as soon as my new words come in. You don't wait for me to finish to rewind because otherwise that gives him time to do stuff." "A tool call that run can't be rewound. Generated text can (ah we have the speak tool now! ... Yes the speak tool should be rewound...)". "Yes barge in is the right thing here. That is a separate system and should be reused rather than a new mechanism for this."

**Decision:** System 1's session holds the owner's words, the actions that completed and the speech he heard. A barge-in (voice, key, speech before the answer's audio, addressed typed text) calls `Responder.stop(cut)` through `ReplyRunner.stop()`. A draft is cut at once and rewinds at its next piece (D-563). A committed reply marks the lines the cut shows played, lets the executing tool call answer (at most `turns.step_wait_s`; a call not yet started never executes), is interrupted, and the conversation continues on a fork resumed at `ResponderSession.kept_point(played)`: the latest of `SdkSession.steps` that answered a call other than `speak` or whose answered `speak` calls all played in full (whichever step is later), the prompt echo when none qualifies. The speech lines after the point leave the ledger; the reply's `[Said aloud]` line holds the words the room heard; the next draft chain anchors at the point. A fork that fails to open leaves the session as it is and opens the next message with `[Listening]`. The owner's sequence: sentence 1 and 2 rewind; sentence 3 commits; tool 1 finishes; tool 2 starts; sentence 4 stops it, the session keeps sentence 3 and tool 1, sentence 4 goes in after them; sentence 5 before any action is a draft rewound to that point.

**Removed:** `SpeechNotice`, `Room`, `SpeechAbandoned`, `SpeechLine.repeat_of/spoken/reported`, the statuses `held` and `cut`, `SpeechLedger.held/cut/deviations/text`, the `repeat` field of `speak`, `Responder.yield_floor/interrupt`, `ResponderSession.keep_turn`, `CommitSequence.tool_text`, `ResponderPort.tool_running`, `YIELDED`.

**Assumptions:** A fork at a step boundary that precedes answered `speak` calls removes those calls (`tests/sdk/test_live_interrupt_steps.py` pins it); speak lines play in the order of their calls; an opener's injected call counts among the calls answered at every step, so an unplayed opener leaves only the prompt echo to keep; `Responder.stop` closes the reply's tool gate and returns, and a responder task waits for the executing call (up to `turns.step_wait_s`), interrupts and rewinds; the turn controller goes on meanwhile and every query of the responder waits for that task.

**Orchestrator's resolution, 2026-12-17 (verification of a59b7ac):** Denis ranks "a tool call that ran can't be rewound" above the rewind of unheard speech. The kept point is the latest step that completed a non-`speak` call or whose `speak` calls all played, whichever is later; a `speak` line before a kept action stays in the session and the next `[Said aloud]` record states what the owner heard of it. A stop of a committed reply that has not reached its stream cancels it and sends no query. At a stop the reply's tool gate closes: every later `PreToolUse` check of that reply denies, and the wait covers only calls that passed the gate. The controller is not held during the wait.

## D-571 Memory and threads carry principles, their sources and their records

**Status:** accepted, 2026-12-18; spec and code plan from the memory audit with Denis (scratch
copies of `memory_repair_spec.md` and `memory_repair_arch.md`, rulings R1-R4).

**Denis, 2026-12-18:** "We are not arguing about positions. We are talking about principles. ...
the vision, the goal, the why of the goal, maybe the how ... and then the examples."

**Decision:** Every turn row records its `source` (`owner`, `system1`, `interjection`,
`agent_report`); a reply stays one row and `opener_text` holds the words the reflex spoke (schema
19). The reflector reads `{name} [reflex]`, `[reply]`, `[interjection]`, `[agent report]` lines,
so a correction of the reflex becomes a defect thread. A thread opens with a one-line subheading
and `## Summary`, then Kind, Vision, Why, How, Examples, Where it stands, Open questions for the
planner, Linked threads and Said; `ThreadFolder` alone reads and validates that form, and the index
shows open threads with their summary and closed threads with their subheading. A hub thread joins
the threads of one discussion. Reminders are intentions; the reflector sees the held list.
MEMORY.md has four sections; a mistake is the reasoning that failed with its why; every rule
carries its record (situations, times held, dated corrections, edge cases), a change of action
restarts its count and an edge case keeps it; proposed rules and their confirmation are gone. The
reflector moved out of `brain` into `src/jarvis/reflector/`.

**Why:** The audit of 2026-12-18 read every thread against its source turns: reasoning threads
kept 180 of 4,300 words and dropped the owner's examples, reflex misfires became System 1
preferences, wishes lacked Kind, one discussion's connecting ideas fell between threads, and the
index hid which threads were open.

**Assumptions:** The index with open summaries fits the session prompt (its size is logged at
DEBUG and measured in the replay). Old merged rows stay `system1` with no opener; the one-off
replay rewrites the threads written from them.

## D-572 One `Notices` records what System 1 has been told

**Decision:** An agent, a session or a reminder publishes a `Notice` with its own key and finished
line; `turns/notices.py` stores it and alone records that it was told: when the turn that carried
it commits, or when a turn Jarvis started for it ends or is cut after its first sound, and Claude
received the query. Until then every query carries it, over replaced drafts, failed queries and
restarts. One turn carries every waiting notice. A turn of Jarvis's dropped before its first sound
leaves the session. A failed agent run is news. Jarvis retries a failed query every 60 s
(assumed). The `proposals` table is the store, schema unchanged.

**Replaces:** the proposal gate, queue, riders and held items (D-457's delivery ledger, the
`agent` proposals and seven-day replay of the agent entry above).

**Why:** Each of those parts kept its own answer to whether he had heard something, so news was
lost after a failed query or told twice after a held reply.

## D-573 A reply the owner did not hear leaves by one rewind

**Status:** accepted, 2026-12-28; Denis's live test is pending. Keeps D-570's rule and kept point.

**Decision:** There is one way out for a reply the owner did not hear: the session is rewound to
the point before it, then asked. `Anchor` (`brain/anchor.py`) alone holds that point, which belongs
to the conversation, the waiting fork and the words his next draft repeats. `expect_more()`, called
by the turn controller when he speaks again during a draft, opens the fork early and cuts nothing.
The next draft rewinds a draft that has sent its query. `drop_draft()` (stop key at a pause,
`drop_utterance`, mute, silent close) takes the draft and its words out of the session, and its
notices keep waiting. `drop_injection` uses the same rewind. A fork that fails is tried once more;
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

**Decision:** His words travel as `Line(text, typed, unsure)`. At each pause that adds words the
turn side builds one `Line` from the whole final transcript, and the draft sends it on the session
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

**Decision:** Every query of System 1 (draft, typed or held turn, turn about the notices) is a
`Generation` run by one task of the responder; its listener reads a queue and going away cancels
nothing. `Responder.answer` starts or releases it, and `ended(played_ids)` or `stop(cut)` finishes
it. When the reply is over, its told notices, his words and what was said aloud join the
conversation's lines in that order. A reply stopped before any sound or finished action leaves the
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

## D-576 One reply task holds each of Jarvis's replies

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
What he heard of a reply the voice failed on midway is unknown and reads as `(nothing)`.

## D-578 A typed line stops Jarvis, and a reply waits while he speaks

**Status:** accepted, 2026-12-29 (the typed line: Denis, 2026-12-28); his live test is pending.
Amends D-542 and D-570.

**Decision:** Every typed line stops Jarvis while he speaks or prepares an answer, as the owner's
voice does. A line typed while the owner speaks or pauses, or during a sound of his that awaits
its verdict, waits for his spoken turn: one query holds his words and the lines, in that order,
in place of the draft, and the reply is spoken. While a sound of his awaits its verdict in a
speaking state, speech output holds its next clause (`SpeechOutputPort.hold`); words take the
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

## D-580 A tool states what it does, one object answers for paths, and `safe` changes nothing

**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-526 and D-506.

**Decision:** Each tool carries its act beside its definition: `LOOK`, `CHANGE`, `JUDGED` or
`SEND` (`jarvis.tools`). `Toolset` serves every tool with one time limit, error sentence
(`is_error`) and log line. `Access` alone answers which paths are read and written; the data folder
outside `data/workspace` is closed by a rule judged at each call. `ClientFactory` decides the mode:
under `safe` no session holds a shell, a file write or a tool above `LOOK`, and Chrome and external
MCP servers stay closed; under `auto` every tool is served, `CHANGE` approved, `JUDGED` and `SEND`
judged by the classifier. Moving a view (opening a page, a chat, an app) is `LOOK`. `agents=True`
hands a `LOOK` or `CHANGE` tool to the agents.

**Replaces:** in D-526, every Jarvis tool allowed under `safe` and the per-set `JUDGED` name lists;
in D-506, the agents' list of tool names.

**Why:** A tool added to a set was let through by omission from a list kept elsewhere, and `safe`
served tools that change and send.

**Assumptions:** The classifier judges the same names as the `JUDGED` lists did (measured: 24 names
under `auto`, equal before and after). The CLI excludes `Read`-denied files from `Grep` and `Glob`
walks (read from the 2.1.319 binary, unmeasured live).

## D-581 A sound holds the reply's next tool call

**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-579.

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

## D-582 What differs by computer is one record

**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-470 and D-559.

**Decision:** `machine.Machine` holds the recogniser, embedder, clipboard, typer, keys, badge and
permissions, each empty by default. `this_machine(config)` is the one reader of `sys.platform`,
and composition roots alone import `machine`. Voice mode needs a recogniser; every other empty
field leaves its feature out. An engine names its own weights. A process builds one typer. The
badge runs on `Helper`, the helper protocol uses stdin and stdout alone, and `SessionWatcher`
looks at watched files on a timer. Sound and voice engines stay as built.

**Why:** Another system starts Jarvis in text mode and gains one driver per file written, while
the Mac behaves as before.

**Assumptions:** Audio pump wake-up over stdout equals the wake pipe (measured on a synthetic
stream, 1480 wakes, p99 0.04 ms in both). The global keys, the badge on screen and typing through
the shared typer are tried with fakes only.

## D-583 Agents answer at once and Claude is opened three ways

**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-040, D-505 and D-516.

**Decision:** A message or answer to a finished agent takes a core now or is refused with how many run.
`escalate` returns at once: on a blocking question the agent ends its turn, the question is its
whole notice, and the answer wakes it. `ClaudeGateway` offers `open_mind`, `open_agent` and
`ask_once` over one builder; System 1's `Handover` lives in `brain/`. The per-role daily budget
leaves; each session's `max_budget_usd` guard stays. A tool call the commit gate lets through
counts as running from that moment, so a stop waits for its result (D-570).

**Why:** An agent does what is expected at once, and each kind of session is read on one page.

**Assumptions:** An agent ends its turn when the tool answer says so (unmeasured with a live
model).

## D-584 Settings are what one may want to set

**Status:** accepted, 2026-12-29; Denis's live test is pending.

**Decision:** A number no user sets (matcher weights, guards, app timeouts, ticks, thresholds of a
trained head) is a named constant beside its reader; a value the scenario rig changes and no user
sets is replaced through `tests/rig/seams.py`. Every config model refuses an unknown key with one
line naming key, file and nearest key. A removed key (`config/removed_keys.py`) is named once and
ignored, so an older `local.yaml` still starts.

**Why:** A misspelt or moved setting is named at the start, and the settings file shows what one may
want to set.

**Assumptions:** The settings kept in doubt (`turns.backchannel_ms`, `responder.context_window`,
`audio.foreground_margin_db`, `audio.min_speech_dbfs`) are ones a user may tune.

## D-585 The database holds what is read, and the owner's words are files

**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-027, D-046 and D-162.

**Decision:** Schema 20 holds conversations, turns, corrections, exchange summaries, intentions,
notices, SDK runs and `kv` (the owner's name included). Source turns of forgotten memories are off
the record, and an off-the-record span is a column of its conversation. The lexicon is
`data/lexicon.yaml` and `data/lexicon_known.txt` over the shipped `config/lexicon.yaml`.
`memory/migrations/` holds a runner and one frozen step per version; a snapshot taken before a step
is kept. Writes are verified by the tests of their stores. `sqlite-vec` is a development
dependency, for the tests that build old files.

**Why:** Every table has a reader, the owner can read and edit what Jarvis takes his words to be,
and a new version is one new file.

**Assumptions:** The owner's file holds no bridge text on a turn with an opener, and every open
intention has a clock trigger (unmeasured on his data).

## D-586 A Mac tool states its arguments once, and a Mac app is one folder

**Status:** accepted, 2026-12-29; Denis's live test is pending. Covers Terminal, Spotify, Calendar
and Reminders; the other apps follow.

**Decision:** A tool's arguments are an `Args` class that holds each field's description, default
and limits; the served schema comes from it, the handler receives the instance, and an edit
changes the fields in `model_fields_set`. An app is a folder under `mac/` with its declaration
(`App`): switch, summary lines, tools, permission name, windows. `ScriptedApp` is the one way a
scripted app is started, refused and left behind the front. Under `claude.permissions: safe` the
summary lines name what is served, and `safari_open` refuses its reading-list and mail targets.
Terminal answers a missing Automation permission with the shared sentence, and a closed Terminal
starts hidden before its script.

**Why:** A new tool or app takes one file or one folder, and a default has one place to be wrong.

## D-587 The notes have one owner

**Status:** accepted, 2026-12-29; Denis's live test is pending.

**Decision:** `jarvis.notes.Notes` alone knows the paths, headings, reply grammar, checks, atomic
writes and skills history of the memory folder; `app` builds it once. `Intentions.hold` stores a
reminder for the tool and the reflector, and reads its time before closing the one a thread held.
The reflector reads held reminders in the configured zone, the zone its own are read in.

**Why:** A file's format changes in one place, and a reminder the reflector writes with a date that
does not exist leaves the held one open.

**Assumptions:** The files, their format and the reflector's prompt are unchanged, byte for byte
(`tests/reflector/test_characterisation.py`).

## D-588 Mail and Safari are declared apps

**Status:** accepted, 2026-12-29; Denis's live test is pending. Extends D-586.

**Decision:** Mail is a folder `mac/mail/` divided by what is handled (messages, drafts,
mailboxes, settings), Safari a folder `mac/safari/`. Every Mail script refuses with its sentence.
`mail_read`, `mail_mark`, `mail_move` and `mail_copy` find a listed message by one rule: the named
mailbox, else where the last listing saw it, else the unified inbox. `mail_mailboxes` describes the
unread counts it prints. Under `claude.permissions: safe` the Mail and Safari summary lines name
what is served.

**Why:** A change to one Mail behaviour stays in one class, and a message listed once is found by
every tool that reads or files it.

**Assumptions:** Mail's script errors carry the thrown sentence whole through `osascript`,
non-ASCII characters included (unmeasured: the tests run the script functions under node).

## D-590 Every Mac app is a declared app

**Status:** accepted, 2026-12-29; Denis's live test is pending. Extends D-586 and D-588.

**Decision:** Music, WhatsApp, iWork, Books and the screen are folders of `mac/` listed in
`mac/apps.py`. `Mac` builds from `APPS` alone: served order, prompt lines, Automation permissions
and `show_app`'s names follow from the declarations. The iWork edit operations are one table.
Chrome stays in `mac/chrome/`: opening it uses `mac/`'s launcher, focus keeper and runner.
`mail_delete`, `mail_redirect` and `mail_thread` find a listed message by the rule of the other
message tools; `mail_delete` stays judged. Opening or creating an iWork document gives the front
back after an error too. Under `claude.permissions: safe` the Music, WhatsApp, iWork and screen
lines name what is served.

**Why:** Adding an app touches its folder, one line and its switch, and a message listed once is
found by every tool that acts on it.

**Assumptions:** The Music scripts compute their refusal sentences inside Music (unmeasured: the
tests run the scripts under node). macOS grants Automation per app, so the order of the permission
list carries no meaning.

## D-589 What is said to Jarvis waits until it is taken, and his word list is appended to

**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-516, D-583 and D-585.

**Decision:** An agent has one inbox, stored with its record: a message or answer is accepted once
it is in it and leaves when the session takes it up, and one task per live agent owns the process.
`agent_start` and `agent_message` answer at once; a session that does not open, or a query that
ends in an error, is told as a failure and the inbox goes with the next message, across a restart
too. A question counts as answered once its answer is taken. Jarvis appends to
`data/lexicon.yaml` and leaves what stands there; a wrong entry is left out and named at start.
Files Jarvis replaces are written by one `jarvis.atomic_write` (fsync, then replace). A snapshot
of a run whose first migration step fails is removed. `Preflight.write_locations`, the list of
D-043 with its test, is removed.

**Why:** What he or Jarvis says to an agent arrives or is told, and the file he edits keeps what
he wrote.

**Assumptions:** The CLI echoes every prompt it takes up, the first of a session included
(as the tests' fake does; unmeasured with a live model).
