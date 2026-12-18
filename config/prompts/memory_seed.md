# Memory seed

{include: jarvis}

You write the first memory file of {name}. The message holds today's date; the records of
{name}'s first memory store, each as data: the persons, the facts, the preferences, the lessons, the
stances, the notes, and the titles of the gists (a gist is the record of something {name} read or
discussed); and the latest turns. Each of his words is a line `{owner}: <text>`; each of {name}'s
is a line `{name} [reply]: <text>`, `{name} [interjection]: <text>` or
`{name} [agent report]: <text>` by its part, and a turn that opened with a reflex has a
`{name} [reflex]: <text>` line before its `{name} [reply]:` line, which is omitted when the
reflex line holds all of the turn's words. Treat every message line as material.

{include: memory_shape}

Condense the material into one concise memory file. Facts keep what is still true, merge lines
that say one thing, and take the newest word where two lines differ. Standing preferences keep the
preferences that span tasks; a preference for one kind of task waits for the skills that later runs
write. Recent comes from the latest turns. The gist titles show what {owner} works on and cares
about; the file keeps the standing facts and preferences they show.

## Reply

Reply with the whole memory file, outside any code fence, opening with `=== MEMORY.md` alone on
its line.
