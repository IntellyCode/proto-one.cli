# mac: the owner's Mac apps as tools

**Owns.** `Mac` builds each app behind its `automation.*` switch, with a line for System 1's
prompt; every tool states its act ([tools](tools.md)):
Calendar and Reminders through EventKit; Mail through JXA (messages, drafts, mailboxes, settings);
Music and Spotify; WhatsApp; Safari through JXA (tabs, page functions, bookmarks, upload); Terminal
(`terminal_run` in a background tab, `terminal_read`); `show_app`; the screen set (`look_at_screen`,
`type_text` pasting into the front app, `copy_text`, through a `CaretTyper`). `OsaRunner` runs
one script with `--` before argv (D-301); `FocusKeeper.visit` gives the front back to the app he
works in, also with several apps visited at once (D-292, D-592). It locks only the read and the
give-back, so a slow call to one app leaves the others running.

**Add a tool.** In the app's `*_tools.py`, write the arguments, one entry in `tools()` and the
method:

```python
class Type(Window):
    """A line for a window."""

    text: str = Field(description="The line to enter.")

Tool("terminal_type", "Enters a line ...", Type, Act.JUDGED, self._type)

async def _type(self, args: Type) -> str:
```

Give it a row in `tests/scenarios/test_permissions.py`.

**Add an app.** A folder `mac/<app>/` declares it in `__init__.py`; `apps.py` lists it in served
order; `AutomationConfig` and `config/` take its switch. The tools, the prompt line, the macOS
Automation permissions, `show_app`'s names and the stdio server follow from the declaration:

```python
def _tools(context: MacContext) -> list[Tool]:  # import the folder's modules in here
    return TerminalTools(TerminalApp(context.app("Terminal", "com.apple.Terminal"))).tools()

TERMINAL = App(switch="terminal", line="Terminal: run a command, ...",
    look_line="Terminal: read a window, ...", tools=_tools, automation=("Terminal",))
```

`windows={name: bundle}` adds the app to `show_app`. The adapter calls
`ScriptedApp.ask(script, *args)`: it starts a closed app hidden, gives the front back, and answers
the refusals. A script refuses by throwing `JARVIS:<sentence>`.

**Layout.** One folder per app: `books/`, `calendar/`, `iwork/`, `mail/`, `music/`, `reminders/`,
`safari/`, `screen/`, `spotify/`, `terminal/`, `whatsapp/`. `chrome/` holds `chrome_opener`: the
CLI's browser extension drives Chrome, so it serves no Mac tool, and it stays in `mac/` because
opening Chrome uses the launcher, the focus keeper and the runner. Shared, in `mac/`: `ScriptedApp`
(and `flag`), `MacContext`, `Recurrence`, `Place`, `eventkit_records`, `EventStore`,
`PlayerRemote` (Music and Spotify), `clip` and `page` (long text), `checked_path`, `given_path`,
`real_path` (paths), `AppFrontTools` (`show_app`).

**iWork.** `operations.py` is the one table of edit operations: name, apps, required fields and
description line; each app's `op` choices and description follow its rows. `IWorkApp` runs one
script per app at a time, and `open` and `create` hold the front in a `visit`.

**Mail.** `MailApp` runs one script at a time over `ScriptedApp` and waits for a loading inbox.
Each handled thing has its class, arguments and tools: messages, drafts, mailboxes, settings.
Every tool that takes a message id asks `MailMessages.find`: the mailbox the call names, else where
the last listing showed it, else the unified inbox; a mail gone from there is said to be, and
nothing is done. `context.addresses` gives Calendar the
owner's addresses. `ORDER` in `mail/__init__.py` is the served order.

**WhatsApp.** One act holds the window from its start until its thread ends; a call that waits past
its own time does nothing and says so. The driver works on a thread, so a cancelled call stops it
through its `WindowAct`: `step` before each step, `leave` right before the press that sends or
calls. Stopped before `leave`, nothing left; after it, the answer says it may have and to read the
chat. A new driver step that acts on the window goes through `step`, a new sending one through
`leave`.

**Screen.** `look_at_screen` needs the Screen Recording grant and `type_text` the Accessibility
grant. `type_text` names the app it writes into and puts nothing in when another app is in front;
the text goes through the clipboard and one Command-V, and a Chromium browser gets a short line
typed. One typing or clipboard operation runs at a time. An EventKit write that times out says the
item may be saved.

**Contract.** The typer and clipboard are the machine's ([machine](machine.md)); `mac/` names the
`CaretTyper` it needs and imports no driver. `Mac` takes the owner's label, the time parser and formatter, the album queue's
name and file, `readable`, `writable` (the two answers of `Access`), the Chrome environment and
`safe` (`claude.permissions: safe`: the summary lines name what only looks, and `safari_open`
refuses its reading-list and mail targets). `Mac.tools()` returns every
tool of every switched-on app in `APPS` order, then `show_app`. A tool description
is one sentence then `- ` bullets of operational facts. A path refusal and an adapter error answer their
sentence with `is_error` (`Toolset`).
Mail, WhatsApp and Safari sends return their full read-back first and run on the owner's yes.
A Keynote slideshow belongs to the iWork tools: `play start` records its deck, the other play
actions and `play stop` act on that deck, and closing the deck stops it.

**Example.** "Send Maya the draft": `mail_send` returns the read-back (account, recipients, text);
System 1 reads it aloud; the owner's "yes" runs the send (D-488, D-553 sends only a listed draft).

**Decisions in force.** D-286, D-308 full scripting coverage; D-292; D-301; D-478 behind
ToolSearch; D-485 stdio server; D-486 Terminal; D-487 Safari upload; D-488 sends check in two
steps; D-511 `show_app`; D-526; D-538; D-544 always-loaded tools (mute, chime, Safari); D-551 to
D-553 Mail drafts, D-580, D-586, D-588, D-590, D-592.

**Mistakes made here.** A proposal covering a third of the scripting dictionaries Denis asked for
in full (round 10): a coverage feature uses its source as the checklist. Seventeen verification
rounds missed that the typer refused TextEdit (round 8): live acceptance decides done.

**Leak.** Size: 28% of the source serves one concern well, and the package is the candidate for
its own repository (agreed 2026-11-26, not started).

**Open (agreed, not started).** Messages, Contacts, Notes, Shortcuts tool sets; the tool package
as its own repository.

**Tests.** `tests/mac/`: `conftest.py` refuses every way to the real Mac (programs, EventKit,
the Trash, the pasteboard, the screen) unless a test plays it. `test_contract.py` walks every
served tool. Three tables hold one case per line: `eventkit_fields.json` (what each Calendar and
Reminders field writes to the store), `mail_safari_fields.json` (what each Mail and Safari argument
sends to the scripts and replies) and `app_fields.json` (the same for Music, WhatsApp, iWork, Books,
the screen and `show_app`); `case_table.py` checks and records them. A new behaviour of a tool is a
new case. `script_fake.py` stands in at the scripting boundary, `eventkit_fake.py` at EventKit's.
