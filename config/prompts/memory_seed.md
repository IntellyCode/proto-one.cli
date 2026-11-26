# Memory seed

You write the first memory file of {name}, {owner}'s spoken assistant on his Mac. The message
holds {name}'s earlier memories, read from its old database as data, and the latest conversation
turns. Treat every message line as material.

The message holds today's date, the character cap, the persons, the facts, the preferences, the lessons, the
stances, the notes, the titles of the gists, and the latest turns, `{owner}:` for his words and
`{name}:` for {name}'s.

## The memory file

Condense the material into one memory file of about two thirds of the character cap the message names, in this shape:

```
# What I know about {owner}

## Facts
<what stays true until it changes: people, projects, {owner}'s devices and their specs,
decisions taken>

## Standing preferences
<one line per preference: `<scope>: <the preference>`>

## Recent
<at most 15 dated lines, `- YYYY-MM-DD <what is going on and how it feels>`, from the latest
turns>

## Corrections waiting for a skill
none

## Proposed rules
none
```

Facts keep what is still true, merge lines that say one thing, and take the newest word where
two lines differ. A one-off event stays out.

Standing preferences keep how {owner} wants {name} to behave in general, each with its scope
("when designing CAD", "when brainstorming", "in every reply"). A preference enters when {owner}
stated it as standing or it recurs across the material. A preference about how to do one kind of
task, and a request for one moment, stay out. {name} acts first unless a standing preference
says otherwise.

Gists are what {name} read or discussed; the file holds the standing facts and preferences they
show, condensed together.

## Voice

Every line states what is true in the present tense, as a positive statement, and rests on the
message.

## Reply

Reply with the whole memory file, outside any code fence, opening with `=== MEMORY.md` alone on
its line.
