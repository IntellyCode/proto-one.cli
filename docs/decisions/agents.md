# Decisions: Agents, Claude Code sessions, news

- Agents are Claude Code sessions Jarvis opens; a message waits in the inbox until taken (D-505,
  D-589).
- News is a `Notice`, told once and carried until then (D-572).
- Messages to the owner's sessions go at once, in his words; watching is a separate tool (D-527,
  D-541).

## D-451 The session bridge reaches the owner's Claude Code sessions
**Status:** accepted, 2026-11-20, orchestrator.
**Amended by:** D-527, D-541, D-572.
**Decision:** `sessions/` reads the registry and transcripts of the owner's Claude Code sessions
and writes to a session's socket; it runs when `sessions.enabled`. A finished session reaches
System 1 as a notice (D-572). Sending and watching are D-527 and D-541.
**Why:** the owner's sessions are his own work beside him, and Jarvis reaches them from talk.

## D-453, D-459 Jarvis's sessions carry the entrypoint `sdk-py-jarvis`; session messages follow the owner's words
**Status:** accepted, 2026-11-22; 453 orchestrator, 459 Denis.
**Amended by:** D-527.
**Decision:** `ClientFactory` sets `CLAUDE_CODE_ENTRYPOINT=sdk-py-jarvis` on every session, and the
registry lists sessions whose entrypoint starts with something other than `sdk-`: the owner's own.
A message to a session carries what the owner asked, in his words. It goes at once (D-527); the
read-back and yes of D-459 left with that entry.
**Why:** Jarvis reaches every session of the owner's and none it opened itself. A message can carry
instructions to a session in bypass mode, so its words are the owner's.

## D-457 Items reach System 1 once and wait for the room
**Replaced by:** D-572.
Every line System 1 is told entered its session once, and news waited for the room. Each part kept
its own answer to whether he had heard something, so one `Notices` records it (D-572).

## D-482 Background subagents and the turns the CLI runs by itself
**Replaced by:** D-505, D-506, D-523.
System 1 held the CLI `Agent` tool and ran background subagents. Jarvis holds its own agents, whose
reports outlast a rewind, a handover and a restart (D-505, D-506).

## D-505 Jarvis's agents are Claude Code sessions Jarvis opens and holds
**Status:** accepted, 2026-11-26.
**Replaces:** D-482.
**Amends:** D-477.
**Amended by:** D-507, D-509, D-511, D-514, D-516, D-523, D-583, D-589.

**Decision:** the component `src/jarvis/agents/` (`Agents`) opens one Claude Code session per
agent as role `agent` through `ClaudeGateway`, on the model and effort `agent_start` names, in
Jarvis's root, with the system prompt `config/prompts/agent.md` (which includes
`decision_making.md`), the Facts and Standing preferences sections of `data/memory/MEMORY.md`,
the owner's skills listing and the brief. The session persists its transcript (`resume` reopens
it under its own id **(a message reopens it, D-516)**), holds the Claude Code default tools at
`permission_mode="auto"` (the write
tools when `ClientFactory` receives write roots), the owner's plugins, and the `jarvis` server:
the Mac tools without the names in `SEND_TOOLS`, plus `escalate`. A `PreToolUse` hook
(`ToolFence`, `fenced_tools`) denies the `SEND_TOOLS` names under every server. The agents'
records (id, name, task, model, effort, status, session id, timestamps, conversation id, report,
questions, error) live in `data/agents/agents.json`, written at every change; a reload brings
live agents back `stopped`, and `Agents.resume` reopens them from their session ids. Entries live
in memory and are rebuilt from the session's jsonl (`get_session_messages`) when a view opens.
`Agents` publishes `AgentChanged`, `AgentFinished` and `AgentAsked`; each `Agent` publishes
`AgentOutput`. `escalate(question, blocking, default)` records the question; a blocking call
waits on a future **(`escalate` returns at once, D-583)** that `agent_answer` resolves and `stop`,
`delete` and `close` resolve with
"The task was stopped"; an answer that finds no waiter reaches the agent as a message from
Jarvis, which reopens a stopped agent. **(every message and answer goes into the agent's one inbox,
D-589)** At most `agents.max_running` agents start or run at once.
System 1's tools are `agent_start`, `agent_list`, `agent_read`, `agent_message`, `agent_answer`,
`agent_interrupt`, `agent_stop`, `agent_resume` and `agent_delete`. **(`agent_resume` left with
D-516)**

**Why:** an agent's reports, questions and conversation live in Jarvis's process and on disk, so
they outlast System 1's rewinds, handovers and reloads; decisions sit with whoever holds the
knowledge. Measured on this machine (2026-11-26): one agent process holds about 210 MiB resident
(logged at each open).

**Answers:** the cap on running agents was set to 2 from a wish for fewer agents, without reading
that the full Jarvis held 16 (round 13): a cap is a guard, and the prompt carries how many agents a
task deserves (D-511).

## D-506 System 1 holds Jarvis's agents in place of the CLI `Agent` tool
**Status:** accepted, 2026-11-26.
**Replaces:** D-482.
**Amends:** D-477, D-484.
**Amended by:** D-507, D-509, D-516, D-523, D-572, D-580.

**Decision:** System 1's session holds the nine `agent_*` tools **(eight, D-516)** and no `Agent`
tool; the
`SubagentFinished` event, the aside handling of subagent turns in `Responder` and
`ResponderSession`, and the rewind's background condition are removed. `AgentFinished` and
`AgentAsked` become `agent` proposals in the proposal queue **(a `Notice`, D-572)** (injection kind
`agent`, signal line
`[Agent <name>]`, expiry one day) and reach System 1 through `inject()`. `Agents.unsettled()`
returns the stored reports and open questions of agents active in the last seven days, **(`Notices`
carries each until told, D-572)** and the app
publishes them at start; the delivery ledger refuses the ones System 1 already received. An agent
whose query ended closes its process and holds status `idle`; `agent_message` or `resume` reopens
it from its session id **(`resume` left with D-516)** (D-505, decision 23). `Agents` receives the
brain's write roots, so an
agent writes in Jarvis's root under `claude.permissions: auto` and reads only under `safe`.
`MindActivity.agents` carries the running agent count.

**Why:** an agent's report and questions live in Jarvis's process and on disk, so a rewind, a
handover, a reload or a restart leaves them waiting for System 1.

## D-507 Agents are research helpers
**Status:** accepted, 2026-11-26. Amends D-505 and D-506.
**Amends:** D-505, D-506.
**Amended by:** D-509, D-511, D-514, D-523, D-580.

**Decision:** an agent finds, reads, runs and reports; `agent.md` states that its work leaves
every file as it found it. **(under `auto` an agent writes, D-523)** Every agent runs on
`agents.model` (Sonnet) at `agents.effort`
(medium); `agent_start` takes `task` and `name`. `agents.max_running` is 2. **(16, D-511)** The
session's
built-in tools are Read, Glob, Grep, WebSearch, WebFetch, Bash, Skill and ToolSearch; `Write`,
`Edit`, `NotebookEdit`, `Agent`, `Task` and the background-task tools are disallowed, so an agent
starts no subagents and `AgentView` draws no nested entries (`AgentEntry.parent` is gone). The
`jarvis` server holds the tools in `JARVIS_TOOLS` **(tools marked `agents=True`, D-580)**
(`agent_opener.py`: Safari browsing and
reading, Mail, Calendar, Reminders, Books and WhatsApp chat lookups) and `escalate`; the
`SEND_TOOLS` fence stays. `Agents` receives no write roots under any `claude.permissions`
setting. System 1 does small changes itself and sends larger builds to the owner's Claude Code
sessions through the session tools. Stored records with the earlier fields load.

**Why:** collaboration keeps the owner in control of changes; a future Jarvis CLI carries workers
with tunable effort. Two agents at a time hold the process memory (about 210 MiB each) small.

## D-509 Round 13 verification fixes
**Status:** accepted, 2026-11-26. Amends D-501, D-502, D-504, D-505, D-506, D-507 and D-508.
**Amends:** D-504, D-505, D-506, D-507, D-508.
**Amended by:** D-523, D-563, D-572, D-589.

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
  auto mode. **(`LONG_WORK_TOOLS` in both modes, D-523)** `SdkSession.aside()`, `TaskEnded` and
  `InjectedReply` leave. (D-504, D-506)
- `Responder._hand_over_floor` sends the queued pieces before the sentence count resets. **(the
  queue left with D-563)**
  (D-501)
- Each transcription start while Input Monitoring is missing sends the helper
  `{"tap": "request"}`; the helper rechecks the grant and recreates the tap once it exists. The
  system prompt shows once under macOS's rules. (D-502)

## D-511 Agents as GPU cores, `show_app`
**Status:** accepted, 2026-11-27. Amends D-505 and D-507.
**Amends:** D-505, D-507.
**Amended by:** D-514.

**Decision:**
- `agents.max_running` is 16, a guard against runaway parallelism; the responder prompt states no
  count.
- `BrainState.running_agents` lists the agents starting or running in start order, kept by
  `BrainReducer` from `AgentChanged`. The GPU block of the brain view lights one tile per running
  agent, Core 1, Core 2 and on, while the agent runs; its caption names the lit cores. The
  transcript and the agent strip show the agents' short names. **(agents show as `Core N`, D-514)**
- `show_app(app)` (`mac/app_front.py`, `mac/app_front_tools.py`) brings forward the window Jarvis
  worked in: Safari raises Jarvis's own window (`SafariApp.raise_own`) and activates Safari,
  Terminal raises the window `TerminalApp` last opened or entered a line in, and Calendar,
  Reminders, Mail, WhatsApp, Pages, Keynote, Numbers, Books, Music and Notes activate with their
  front window. The tool is read-only, joins the Mac tools whenever a driven app is on and serves
  the in-process server and the stdio server alike. `JARVIS_TOOLS` is unchanged.

## D-514 Agents hold cores; the Tasks page shows them as cards
**Status:** accepted, 2026-11-27. Amends D-505 and D-507.
**Amends:** D-477, D-495, D-496, D-505, D-507, D-511.
**Amended by:** D-515, D-516, D-517, D-583.

**Decision:**
- The screen has a third view, Tasks (`VIEWS = ["brain", "transcript", "tasks"]`, Ctrl-G). The
  agent strip leaves the Transcript. Tasks draws the agents with a core as cards (two columns from
  100 cells, one below) and the recent agents as clickable picker rows under them; an opened agent
  fills the page.
  Cards read their live line from `AgentOutput` (`AgentSummaries`), without a model call.
- `agents.max_running` (16) is the number of cores. `Agents` gives an agent the lowest free core
  at its start (`AgentRecord.core`, persisted); the agent keeps it while it runs and for
  `agents.keep_s` seconds (600) after it finishes, then it is recent (`core` None) and the core
  is free. With every core held, a start moves the finished agent idle longest to recent and
  takes its core; with every core running, the start is refused. `resume`, `message` to an idle
  agent and `answer` give a recent agent the lowest free core. **(`resume` left with D-516)** The
  expiry runs inside `snapshot`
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

- The Tasks page has no buttons: a click on a card or row opens the agent, keys act on the
  selection, one hint line names them. The agent view draws the agent's text as markdown with LaTeX
  formulas as Unicode (`unicodeit`, which gave `mc²`, `∑ᵢ₌₁ᴺ xᵢ`, `ℏ²`; `pylatexenc` left `^`/`_`
  markers; `\frac` and `\sqrt` are rewritten first).

**Why:** a core number names an agent in the way the Brain already draws it, and the keep time
bounds the cards on screen while a finished agent stays resumable from Recent.

## D-516 A message resumes an agent; selecting and opening are separate; agents work in the run folder
**Status:** accepted, 2026-11-27. Amends D-514.
**Amends:** D-505, D-506, D-514.
**Amended by:** D-517, D-583, D-589.

**Decision:**
- `Agents.message` wakes an agent that is idle, stopped, failed or recent with the message. The
  agent takes the lowest free core; while every core runs an agent the message is kept, the record
  shows `waiting` (`waiting for a core` on its row) and the agent wakes when a core frees. **(the
  message is refused with how many run, D-583)** The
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

## D-527 Messages to the owner's Claude Code sessions go at once
**Status:** accepted, 2026-11-28.
**Amends:** D-451, D-453, D-477.
**Amended by:** D-541.

**Decision:** how `message_session` and `interrupt_session` reach a session.

**Chosen option:** each call writes the message at once; the read-back, `OwnerTurn`,
`Confirmation`, `Responder.answering` and `sessions.approval_s` leave. `responder.md` states that
a session message goes at once and that a send runs on the owner's own words.

**Reason:** the owner's sessions are his own tools beside him; the classifier (D-526) judges each
message, and the prompt carries the rule of his words.

## D-541 One tool sends, one tool watches
**Status:** accepted, 2026-11-30. Supersedes the arming of D-537 and of D-527.
**Amends:** D-451, D-527.
**Amended by:** D-572.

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

## D-572 One `Notices` records what System 1 has been told
**Status:** accepted, 2026-12-28.
**Replaces:** D-457.
**Amends:** D-125, D-451, D-506, D-509, D-541.
**Amended by:** D-575.

**Decision:** An agent, a session or a reminder publishes a `Notice` with its own key and finished
line; `turns/notices.py` stores it and alone records that it was told: when the turn that carried
it commits, **(when its reply runs to its end or is stopped after its first sound, D-575)** or when
a turn Jarvis started for it ends or is cut after its first sound, and Claude
received the query. Until then every query carries it, over replaced drafts, failed queries and
restarts. One turn carries every waiting notice. A turn of Jarvis's dropped before its first sound
leaves the session. A failed agent run is news. Jarvis retries a failed query every 60 s
(assumed). The `proposals` table is the store, schema unchanged.

**Replaces:** the proposal gate, queue, riders and held items (D-457's delivery ledger, the
`agent` proposals and seven-day replay of the agent entry above).

**Why:** Each of those parts kept its own answer to whether he had heard something, so news was
lost after a failed query or told twice after a held reply.

## D-583 Agents answer at once and Claude is opened three ways
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-040, D-505 and D-516.
**Amends:** D-040, D-505, D-514, D-516, D-570.
**Amended by:** D-589.

**Decision:** A message or answer to a finished agent takes a core now or is refused with how many
run. **(an accepted one waits in the agent's inbox, D-589)**
`escalate` returns at once: on a blocking question the agent ends its turn, the question is its
whole notice, and the answer wakes it. `ClaudeGateway` offers `open_mind`, `open_agent` and
`ask_once` over one builder; System 1's `Handover` lives in `brain/`. The per-role daily budget
leaves; each session's `max_budget_usd` guard stays. A tool call the commit gate lets through
counts as running from that moment, so a stop waits for its result (D-570).

**Why:** An agent does what is expected at once, and each kind of session is read on one page.

**Assumptions:** An agent ends its turn when the tool answer says so (unmeasured with a live
model).

## D-589 What is said to Jarvis waits until it is taken, and his word list is appended to
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-516, D-583 and D-585.
**Amends:** D-021, D-051, D-505, D-509, D-516, D-528, D-583, D-585.
**Amended by:** D-593.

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
(as the tests' fake does; the live check of the agents' inbox passed on 2026-12-29).
