# notes: what Jarvis knows about the owner in files

**Owns.** `data/memory/`: `MEMORY.md`, `threads/open/<slug>.md`, `threads/closed/<slug>.md`,
`skills.json` (the skills the reflector owns); the skills in the owner's skills folder that it
writes, and their git history. `Notes` is the one interface; `app` builds it once. Behind it:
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

**Tests.** `tests/notes/`; `tests/reflector/test_characterisation.py` records, byte for byte, what
each kind of reply leaves in the files.
