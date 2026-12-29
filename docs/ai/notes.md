# notes: what Jarvis knows about the owner in files

**Owns.** `data/memory/`: `MEMORY.md`, `threads/open/<slug>.md`, `threads/closed/<slug>.md`,
`interpretations/`
(the interpretations, `Interpretations`), `skills.json` (the skills the reflector owns); the skills in the owner's
skills folder that it writes, and their git history. `Notes` is the one interface; `app` builds it once. Behind it:
`MemoryFolder`, `ThreadFolder` (the `Thread` model, the index), `MemoryEdits` (replace, append,
delete, section), `ReplyBlocks` (the `=== <path>` blocks), `SkillsHistory`; it writes with
`jarvis.atomic_write`.

**Contract.** `create`, `standing` (`MEMORY.md` whole), `index`, `thread`, `thread_names`,
`for_reflection(said, held)` (the reflector's message sections about the notes; commits the owner's
skill edits first), `apply(reply, said) -> Applied | None` (writes a reply; returns what was written,
the refused skills and the `Reminder`s for the caller to hold; None, nothing written, when
`MEMORY.md` would exceed its cap). The reply grammar is in the `Notes` docstring.

A thread file's first line is its subheading, a plain line, and its `## Summary` section holds a
few paragraphs. Further sections follow in this order: `## Kind` (one line), `## Vision`, `## Why`,
`## How`, `## Examples`, `## Where it stands`, `## Open questions`, and `## Said` last. A subject
omits the sections it lacks. `ThreadFolder.check` requires the subheading and a non-empty Summary.
`MEMORY.md` holds `## Facts`, `## Standing preferences`, `## Recent` and `## Mistakes`, in that
order. A start without `MEMORY.md` writes the file with those four headings. Code builds the thread
index; the model writes only text.

**Decisions in force.** D-498 one memory file read whole; D-499, D-522 learned skills in the owner's
plugin; D-557 threads; D-585 the owner's words are files; D-587 one owner of the notes.

**Mistakes made here.** A 6,000-character cap with a whole-file rewrite (round 13): the pass edits
in place, the guard sits far above working size.

**Complexity leaks.** The formats also stand in `config/prompts/reflector.md` and
`memory_shape.md`, which the model reads.

**Interpretations.** `Notes.interpretations` is an `Interpretations` over `interpretations/`: `open/` and `ready/` hold the
live interpretations, `closed/` the closed ones. An interpretation is one file: the title, `Written <YYYY-MM-DD
HH:MM>`, `## Summary`, `## Interpretation`. Its time is read from that line (the file's time while it holds
none). Before a write replaces or moves a file, the file is copied byte for byte to
`versions/<name>/<YYYY-MM-DD-HHMMSS>.md` (a counter `-2`, `-3` within one second), and every copy of
the name in another folder goes the same way. A draft's own last text needs no copy. `versions/` is a
paper trail that code only writes.

- `index()` lists the open and ready interpretations with title, summary and time, the closed ones in one
  line each.
- `names()`; `find(name)` returns an `Interpretation` (`path`, `folder`, `title`, `summary`, `text`,
  `written`, `closed`, `waits_for_owner`).
- `draft(name)` returns an `InterpretationDraft`: `save(title, summary, waits_for_owner, interpretation)` writes to
  `open/` (waiting) or `ready/`, and `edit(old, new)` replaces the one match in the interpretation; it needs
  an earlier save. An interpretation closed after the draft was made takes no write, and
  `closed_meanwhile` turns true.
- `close(name, reason)` moves the interpretation to `closed/` with the line `Closed <date>: <reason>` last;
  a later draft that saves it opens it again.

**One name, one interpretation.** The owner's editor can write a file back into a folder the interpretation has
left. The interpretation is then the closed copy, else the one written last. A file in another encoding is
read with replacement characters.

Files: `interpretations.py`, `interpretation.py` (the format of the file), `interpretation_draft.py`. A write returns the
sentence the model is told and raises `ValueError` with it when refused. Every write is atomic. The
clock is the `now` argument of `Notes`.

**Tests.** `tests/notes/`; `tests/reflector/test_reflector.py` runs replies into the files.
