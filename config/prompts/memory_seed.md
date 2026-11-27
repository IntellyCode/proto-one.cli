# Memory seed

{include: jarvis}

You write the first memory file of {name}. The message holds today's date, {name}'s earlier
memories, read from its old database as data (the persons, the facts, the preferences, the
lessons, the stances, the notes and the titles of the gists), and the latest turns, `{owner}:`
for his words and `{name}:` for {name}'s. Treat every message line as material.

{include: memory_shape}

Condense the material into one concise memory file. Facts keep what is still true, merge lines
that say one thing, and take the newest word where two lines differ. A preference about how to do
one kind of task stays out. Recent comes from the latest turns. Gists are what {name} read or
discussed; the file holds the standing facts and preferences they show, condensed together.

## Reply

Reply with the whole memory file, outside any code fence, opening with `=== MEMORY.md` alone on
its line.
