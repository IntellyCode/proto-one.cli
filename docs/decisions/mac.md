# Decisions: The Mac apps as tools

- One folder per app, declared once; a coverage feature uses the scripting dictionary as checklist
  (D-590, D-286).
- An act gives the front back; model text reaches a script as argv (D-292, D-301).
- Mail sends only a listed draft (D-553).

## D-286, D-308 The `mac` package covers the apps' scripting surface
**Status:** accepted, 2026-11-14, orchestrator.
**Amended by:** D-586, D-588, D-590.
**Decision:** `src/jarvis/mac/`, one class per file, each app behind its switch, one folder per app
(D-586, D-588, D-590). A coverage feature uses the app's scripting dictionary as its checklist
(Music, Calendar, Reminders, Mail in full). Scripts run in Jarvis's own process, where the terminal
app holds the macOS permission.
**Why:** one component holds the app adapters.
**Answers:** a proposal covering a third of the dictionaries was approved in round 10.
**Dropped:** one MCP server per app, and a subprocess per script spawned by a worker.

## D-292 The focus keeper gives the front back
**Status:** accepted, 2026-11-14, orchestrator.
**Amended by:** D-592.
**Decision:** an act on an app returns the front to the app the owner worked in, on every path,
errors included (`FocusKeeper`, D-592).
**Why:** System Events raises a process by its id, the identity read before the act.
**Dropped:** `tell application ... to activate`.

## D-301 `--` follows every osascript script
**Status:** accepted, 2026-11-14, orchestrator.
**Decision:** model text reaches an osascript script as argv, whole, after `--` behind the last
script line; `-e…` arrives as one argument.
**Why:** `--` closes osascript's options.
**Dropped:** escaping model text into the command line.

## D-478 System 1 carries the full Mac set behind ToolSearch
**Status:** accepted, 2026-11-26.
**Amended by:** D-488, D-544, D-580, D-586.

**Decision:** `MacTools.tools()` returns every tool of every switched-on app set, **(`Mac.tools()`,
built from the declared apps, D-590)** and System 1's
`jarvis` server serves them beside the screen, transcription, `mute`, `reload`, intention and
Claude Code session tools. With `responder.tool_search` on (the shipped default) the session sets
`ENABLE_TOOL_SEARCH=true` and holds `ToolSearch`, so each schema loads when System 1 first reaches
for it. Every tool runs at once except sends: **(a tool's act decides what runs, D-580)** a send
tool stages its send through `ApprovalGate`
and returns the full read-back as its tool result, and the owner's next yes, typed or spoken,
releases it through `confirm_action`. **(the send check is the tool's own `confirm` code, D-488)**
Delete runs at once.

**Why:** System 1 acts on the Mac itself, and on-demand loading keeps the session prompt small
while the whole tool set stays in reach.

## D-485 The Mac tools as a stdio MCP server
**Status:** accepted, 2026-11-26.
**Amended by:** D-488, D-580, D-586.

**Decision:** `src/jarvis/mac_mcp/` serves `Mac`'s tools over stdio (`python -m jarvis.mac_mcp`,
script `jarvis-mac-mcp`), built from the same tool classes Jarvis serves in-process. A YAML file
(`--config`) sets the owner, time zone, read and write folders, deny list and the `automation`
switches. A staged send runs inside its own call; the five staging tools (`mail_send`,
`whatsapp_send`, `whatsapp_send_file`, `safari_submit`, `safari_click`) carry `destructiveHint` and
`openWorldHint`, and a Claude Code session lists them under `ask` in its permissions, so Claude
Code's prompt is the owner's yes. **(the owner's yes is the tool's own `confirm` code, D-488)**

**Why:** every Claude Code session gets the Mac tools, and the owner's yes stays one step before a
send.

## D-486 The Terminal tools
**Status:** accepted, 2026-11-26.
**Amended by:** D-526, D-538, D-586.

**Decision:** `automation.terminal` serves `terminal_run(folder, command)`, which opens a Terminal
window in `folder` and runs `command` through AppleScript `do script`, `terminal_type(window,
text)`, which enters a line in a window's selected tab, and `terminal_windows`. **(one folder
`mac/terminal/`, with `terminal_read`, D-586; the tab opens in the background, D-538)** Every
command runs; **(under `auto` the classifier judges it, D-526)**
the folder must exist. Terminal's scripting needs the Automation permission only.

**Why:** Claude Code and any shell command start from Jarvis's voice, and `do script` needs no
Accessibility.

## D-487 Safari upload through the page
**Status:** accepted, 2026-11-26.
**Amended by:** D-588.

**Decision:** `safari_upload(tab, path, selector)` reads the file under the read rules (up to
20 MB), sends it in base64 chunks of 192,000 bytes, one `do JavaScript` call each, into a page
buffer, builds a `File` in a `DataTransfer`, assigns `files` to an `input[type=file]` and
dispatches `input` and `change`; any other element receives `dragenter`, `dragover` and `drop`.
The tool reads the input back and compares name and size. Tests run the page scripts under node with
stub pages.

**Why:** the page route works with Safari in the background and needs no Accessibility.

## D-524 Chrome is ready when its extension is on the bridge
**Status:** accepted, 2026-11-28.
**Amended by:** D-584.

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

## D-538 terminal_run opens its tab in the background
**Status:** accepted, 2026-11-30.
**Amends:** D-486.
**Amended by:** D-586.

**Decision:** whether opening a Terminal tab brings Terminal forward.

**Chosen option:** `TerminalApp.open` runs `do script` without `activate` and reads the id of the
window that holds the tab `do script` returns. The app in front keeps the focus; on a Mac set to
prefer tabs the tab joins the front Terminal window. `show_app` brings Terminal forward when the
owner asks.

**Why:** Terminal's scripting creates no tab (`make new tab` fails with "AppleEvent handler
failed", measured 2026-11-30), and `do script` without `activate` left Finder in front while the
new tab opened (measured with Finder in front).

## D-551 Mail drafts: open, add text, close saved or unsaved, list, delete by id
**Status:** accepted, 2026-12-03.
**Amended by:** D-553, D-588, D-590.

**Decision:** the draft tools are six: `mail_draft_open` opens a new message, a reply or a forward
in a Mail window in front; `mail_draft_text` pastes text at the caret of any open draft through the
typer, the one path every draft takes; `mail_draft_save` saves an open draft in Drafts and closes
its window, answering the saved copy's `id:`; `mail_draft_discard` closes an open draft unsaved and
deletes a named saved copy with it; `mail_drafts` lists the open drafts and the saved drafts;
`mail_draft_delete` deletes one saved draft by its message id. An open draft is addressed by its
`draft:` position in Mail's list and its subject, which the script checks before it acts.
`mail_send` sends only an open draft, chosen by its `draft` number and `subject` from the
`mail_drafts` listing, **(the tools are the drafts class of `mac/mail/`, D-588)** after the
read-back and the owner's yes. A new email is sent by opening a draft, adding its text and sending
that draft; `mail_send` takes no recipients, body, sender, signature or attachments. A draft's body
is never set through scripted `content`; open creates the message empty and add text writes it.

**Chosen option:** the open-draft position addresses the draft because Mail reports id 0 for every
outgoing message, so `byId` cannot find one. Saved drafts keep their Drafts message id, which Mail
reports. The former `mail_compose`, `mail_discard` and draft editing are removed. Sending stays on
the `mail_send` read-back and approval.

**Why:** the owner opens a draft, writes into it and closes it saved or unsaved; each tool does one
of those acts, and every id comes from `mail_drafts`, so no tool guesses which draft is meant.

## D-552 Mail mailboxes read like a file; threads from headers
**Status:** accepted, 2026-12-03.
**Amended by:** D-588, D-590, D-592.

**Decision:** `mail_mailboxes` gives each mailbox's name with its unread count: the All mailboxes
(All Inboxes, All Sent, All Junk, All Bins, All Drafts), On My Mac, and each account's mailboxes.
`mail_list` reads one mailbox newest first, `n` at most 200 and `offset` from the newest, with
`unread_only` and `flagged_only`. `MailLister` reads the ids and dates of the mailbox in bulk, sorts
them by date in the script, and reads the messages of each page by byId; the total is the count of
ids. The reply opens with the range and the total, as in `messages 1-20 of 14,479`. `mail_read`
locates a message by byId through a map that each listing fills with the account and mailbox of
every message it lists; an id missing from the map is read from All Inboxes. **(`MailMessages.find`
answers for every tool that takes an id, D-588, D-590, D-592)** `mail_thread` takes its candidates
from the message's own account's inbox and sent mailbox, the newest 50 whose subject, without `Re:`
and `Fwd:` prefixes, equals the message's; their headers are read by byId, and a candidate whose
read fails is counted and skipped. A message on On My Mac uses All Inboxes and All Sent. The thread
holds each message linked to the root through Message-ID, In-Reply-To and References, oldest first.
A reply under another subject stays out of the candidates.

**Why:** the owner browses a mailbox as a list, newest first, a page at a time. A bulk id and date
read covers the 14,479 messages of All Inboxes, and per-message reads run only for the page shown.
The header links are the only link the messages carry.

**Measured on 2026-12-03:** `mail_mailboxes` 1.2 s, `mail_list` 5–7 s on All Inboxes, `mail_read`
0.8 s, `mail_thread` 5 s.

## D-553 Mail sends only a listed draft
**Status:** accepted, 2026-12-03.
**Amends:** D-488, D-551.
**Amended by:** D-588, D-592.

**Decision:** `mail_send` sends one open draft, named by its `draft` number and subject from
`mail_drafts`, after its full read-back and the owner's yes. A new email is three steps: open a
draft, add text, send that draft.

**Why:** the owner reads and checks mail as he goes, and a draft is the concrete step he can watch
or trust; one path keeps every body pasted, free of the leading empty line a scripted body carries
(measured 2026-12-03).

## D-586 A Mac tool states its arguments once, and a Mac app is one folder
**Status:** accepted, 2026-12-29; Denis's live test is pending. Covers Terminal, Spotify, Calendar
and Reminders; the other apps follow.
**Amends:** D-286, D-478, D-485, D-486, D-488, D-538.
**Amended by:** D-588, D-590.

**Decision:** A tool's arguments are an `Args` class that holds each field's description, default
and limits; the served schema comes from it, the handler receives the instance, and an edit
changes the fields in `model_fields_set`. An app is a folder under `mac/` with its declaration
(`App`): switch, summary lines, tools, permission name, windows. `ScriptedApp` is the one way a
scripted app is started, refused and left behind the front. Under `claude.permissions: safe` the
summary lines name what is served, and `safari_open` refuses its reading-list and mail targets.
Terminal answers a missing Automation permission with the shared sentence, and a closed Terminal
starts hidden before its script.

**Why:** A new tool or app takes one file or one folder, and a default has one place to be wrong.

## D-588 Mail and Safari are declared apps
**Status:** accepted, 2026-12-29; Denis's live test is pending. Extends D-586.
**Amends:** D-286, D-487, D-551, D-552, D-553, D-586.
**Amended by:** D-590.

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
**Amends:** D-286, D-551, D-552, D-586, D-588.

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
