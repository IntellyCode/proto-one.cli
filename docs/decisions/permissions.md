# Decisions: Safe, auto, paths, sends

- A tool states its act; `safe` serves only what looks, `auto` the rest, sends and deletes judged
  (D-580, D-526).
- `Access` alone answers paths; data outside `data/workspace` and credentials stay closed (D-580,
  D-224).
- A send takes a second call with a code bound to the whole call (D-488, D-592).

## D-111 The session policy travels in a settings file
**Status:** accepted, 2026-11-13, orchestrator.
**Amended by:** D-580.
**Decision:** every session loads a 0600 settings file with `permissions.deny` (`Read`/`Edit` per
closed pattern, `//abs` form), and the same rules back `FolderPolicyHook`. `Access` holds the rules
(D-580).
**Why:** one credential closure for every session, read-only or writing, under the SDK and the CLI
alike.
**Answers:** three rounds of glob-pattern credential code while Bash stayed open (round 7): the
rule is a principle, and enforcement stays proportionate.

## D-224 Credentials stay closed
**Status:** accepted, 2026-11-13, orchestrator.
**Decision:** credentials, keys and shell configuration stay closed to Jarvis and every task it
starts; the deny list (`access.deny_read`) enforces it. The sentence stating it in the shared
prompt core is absent from today's `config/prompts/`.
**Why:** the boundary holds for every part, so every part is to know it.
**Answers:** a part given the brain's instructions and not its core (round 7): every part shares
the core rules.

## D-275 One access rule
**Status:** accepted, 2026-11-14, Denis.
**Amended by:** D-528, D-580.
**Decision:** `paths.data_dir` is closed to every session apart from `data/workspace`;
`access.deny_read` is the per-Mac deny list, applied through `FolderPolicyHook` and the settings
file. `Access` answers both (D-580). The repository, `models/` and `config/local.yaml` are
readable. `data/workspace` is Jarvis's own folder (D-528).
**Why:** one rule covers Jarvis's data and one list covers what this Mac keeps private, so every
session and search reads the same closed set.
**Dropped:** a separate list of Jarvis's own patterns.

## D-479 One read boundary, writes under auto, the foreground gate for barge-in
**Status:** accepted, 2026-11-26.
**Amended by:** D-523, D-580.

**Decision:** one `ReadCheck` on Jarvis's root and deny list answers every Mac tool's read and
write, **(`Access`, D-580)** by the same rules as the session's `FolderPolicyHook`. Under
`claude.permissions: auto`
System 1's session opens in auto permission mode and writes in the folders of
`responder.write_folders`; under `safe`, or with the list empty, it reads only. **(the
`write_folders` list left on 2026-11-26: under `auto` System 1 writes wherever it reads, and
`Access` answers both, D-580)** `ForegroundGate`
stays as the level check of voice barge-in: speech over playback that it admits for
`audio.barge_in_ms` publishes `VoiceBargeIn`.

**Why:** results land as editable files in the owner's folders, the root and deny list stay the one
boundary for every tool, and barge-in needs a guard against residual echo.

**Answers:** round 10 gave the Books tools their own read boundary after a failure that came from
the test config's narrower root. One boundary serves every tool, and a failing test is diagnosed
first.

## D-488 The send tools check in two steps themselves
**Status:** accepted, 2026-11-26. Replaces the send approval of D-477 (`ApprovalGate`,
`confirm_action`, `drop_action`) and of D-485 (`ImmediateSends`, the client's `ask` rule).
**Amends:** D-477, D-478, D-485.
**Amended by:** D-553, D-580, D-586, D-592.

**Decision:** `mail_send`, `mail_redirect`, `whatsapp_send`, `whatsapp_send_file`, `safari_submit`
and a `safari_click` that submits a form take an optional `confirm` code, through one
`SendApproval` (`mac/send_approval.py`) that `Mac` builds for Jarvis and for the stdio server. A
call without `confirm` returns the full preview and a one-time code bound to the tool and exactly
that preview, **(and to every other argument of the call, D-592)** valid 10 minutes. A call with the
matching code sends once and answers the outcome;
an unknown, used, expired or mismatched code refuses and is spent. The tools carry
`destructiveHint` and `openWorldHint`, and each description tells the caller to send only after
the owner asked for the send, to show him the preview and to call again with the code after his
yes. System 1's prompt carries the same rule. Delete and every other tool run at once.
`mail_redirect` sends in the owner's name and joins the four tools. **(`mail_send` sends only a
listed draft, D-553)**

**Why:** the check lives in the tool, so every client gets it with no client-side rule and no
state in Jarvis.

## D-504 System 1 holds every default Claude Code tool under `auto`
**Status:** accepted, 2026-11-26.
**Amended by:** D-509, D-523, D-580.

**Decision:** under `claude.permissions: auto`, `ClientFactory` opens System 1's session with
`tools={"type": "preset", "preset": "claude_code"}` (`--tools default`) beside its MCP servers.
`disallowed_tools` holds `Agent`, `TaskOutput`, `TaskStop`, `KillShell` and `BashOutput`, **(the
list is `LONG_WORK_TOOLS`, D-523)** which
Jarvis's own agents replace, and, without write folders, `Write`, `Edit`, `Bash` and
`NotebookEdit`. `allowed_tools` holds `Read`, `Glob`, `Grep`, `ToolSearch`, `Skill` and the MCP
names; the permission classifier judges every other call, `FolderPolicyHook` bounds the file
tools and the deny settings apply. `safe` mode and every other role keep their listed tools.
`ResponderSession` passes the read tools alone as `tools`.

**Why:** System 1 reaches `WebFetch`, `SendMessage`, `Bash` and the rest of the default set
without a per-tool list in code.

## D-523 System 1 and the agents hold the tools for work beside the owner
**Status:** accepted, 2026-11-28. Amends D-504 and D-507.
**Replaces:** D-482.
**Amends:** D-479, D-504, D-505, D-506, D-507, D-509.
**Amended by:** D-580.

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

## D-526 Jarvis's one-way tools reach the permission classifier
**Status:** accepted, 2026-11-28.
**Amends:** D-486.
**Amended by:** D-580.

**Decision:** which Jarvis tools Claude Code's auto-mode classifier judges for System 1.

**Chosen option:** each tool set declares `JUDGED`, beside its `SUMMARY`; **(each tool carries its
act, D-580; `transcribe` left with D-536)** `MacTools.judged()`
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

## D-528 Jarvis keeps what it makes in its workspace
**Status:** accepted, 2026-11-28.
**Amends:** D-275.
**Amended by:** D-580, D-589.

**Decision:** where Jarvis's sessions write files of their own.

**Chosen option:** `<data_dir>/workspace/` (`PathsConfig.workspace_dir`), created at startup, is a
read root of System 1, the agents and the Mac tools in both modes and a write root under `auto`.
`WorkerPolicy.deny()` closes the rest of the data folder by one pattern pair per entry directly
inside it other than `workspace`, **(`Access` judges it at each call, D-580)** both spellings, read
at each call; the settings file and
`FolderPolicyHook` take the same list. `Preflight.write_locations` lists the workspace folder.
**(removed, D-589)**
Body facts say "I keep what I make in my workspace, ..." under `auto`.

**Reason:** Claude Code's deny rules win over allow rules and a `!` carve-out reaches no `//`
rule (permissions documentation, "Read and Edit"), so the open folder is expressed by denying its
siblings. The settings file holds the per-entry pairs and no rule for the bare data folder, which
the CLI reads as the folder and everything in it. Measured with the bundled CLI and the scripted
proxy (research/notes/r13d_approval.md): Read and a Bash write inside `workspace` pass; Read, `cat`
and a redirect into `memory` and `cat` of `jarvis.db` are denied; an entry created after the
settings file stays open to the CLI until the next session start.

## D-580 A tool states what it does, one object answers for paths, and `safe` changes nothing
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-526 and D-506.
**Amends:** D-111, D-275, D-478, D-479, D-483, D-485, D-488, D-504, D-506, D-507, D-523, D-526,
D-528.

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

## D-592 A Mac call acts on what the owner approved and was shown, and a stopped act says what left
**Status:** accepted, 2026-12-29; Denis's live test is pending. Amends D-292, D-488 and D-553.
**Amends:** D-292, D-488, D-552, D-553.

**Decision:** A send code is bound to the tool, the preview and every other argument.
`MailMessages.find` is the one place that says where a listed mail is: the last listing that showed
it, for every tool that takes its id. One WhatsApp act holds the window until its thread ends; a
cancelled call stops it before its next step, and once the step that sends or calls is passed the
answer says it may have left. `FocusKeeper.visit` gives the front back to the app he works in with
several apps visited at once. A playlist add with an unknown id adds nothing; a calendar or
reminder edit that fails rolls the object back.

**Why:** these tools send, move and delete in his name. A thread cannot be cancelled, so the driver
asks before each step.

**Assumptions:** `EKObject.rollback` restores an item whose save was refused (the selector exists;
its effect on a real store is unmeasured). A press that reports success has sent.
