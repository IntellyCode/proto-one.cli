# mac: the owner's Mac apps as tools

**Owns.** 76 files. `Mac` composes the tool sets, each behind an `automation.*` switch,
each with a one-line `SUMMARY`; every tool states its act ([tools](tools.md)):
Calendar and Reminders through EventKit; Mail through JXA (reader, lister, editor, drafts, sender);
Music and Spotify; WhatsApp; Safari through JXA (tabs, page functions, bookmarks, upload); Terminal
(`terminal_run` in a background tab, `terminal_read`); `show_app`; the screen set (`look_at_screen`,
`type_text` pasting into the front app, `copy_text`, through a `CaretTyper`). `OsaRunner` runs
one script with `--` before argv (D-301); `FocusKeeper` gives the front back (D-292).

**Contract.** The typer and clipboard are the machine's ([machine](machine.md)); `mac/` names the
`CaretTyper` it needs and imports no driver. `Mac` takes the owner's label, the time parser and formatter, the album queue's
name and file, `readable`, `writable` (the two answers of `Access`) and the Chrome environment. `MacTools.tools()` returns every
tool of every switched-on set in set order. A tool description
is one sentence then `- ` bullets of operational facts. A path refusal and an adapter error answer their
sentence with `is_error` (`Toolset`).
Mail, WhatsApp and Safari sends return their full read-back first and run on the owner's yes.
A Keynote slideshow belongs to the iWork set: `play start` records its deck, the other play
actions and `play stop` act on that deck, and closing the deck stops it.

**Example.** "Send Maya the draft": `mail_send` returns the read-back (account, recipients, text);
System 1 reads it aloud; the owner's "yes" runs the send (D-488, D-553 sends only a listed draft).

**Decisions in force.** D-286, D-308 full scripting coverage; D-292; D-301; D-478 behind
ToolSearch; D-485 stdio server; D-486 Terminal; D-487 Safari upload; D-488 sends check in two
steps; D-511 `show_app`; D-526; D-538; D-544 always-loaded tools (mute, chime, Safari); D-551 to
D-553 Mail drafts, D-580.

**Mistakes made here.** A proposal covering a third of the scripting dictionaries Denis asked for
in full (round 10): a coverage feature uses its source as the checklist. Seventeen verification
rounds missed that the typer refused TextEdit (round 8): live acceptance decides done.

**Leak.** Size: 28% of the source serves one concern well, and the package is the candidate for
its own repository (agreed 2026-11-26, not started).

**Open (agreed, not started).** Messages, Contacts, Notes, Shortcuts tool sets; the tool package
as its own repository.

**Tests.** `tests/mac/`.
