# lexicon: the owner's words

**Owns.** `Lexicon`: shared terms with aliases, a phonetic key, the seed `config/lexicon.yaml`,
ordinary-word sets, `correct_now` (the owner's correction of a misheard word stored as a term and
an active alias). The matcher corrects each final transcript; the wake word reads it.

**Sources.** `word_sources` reads `/usr/share/dict/words` and the Parakeet vocabulary when each
exists; a missing file contributes no words and logs one INFO line.

**Decisions.** D-021 greedy decoding plus a post-hoc matcher (101 of 126 terms right, 0 wrong);
D-051 the owner's repeat activates an alias at once; D-211 no fillers in the lexicon.

**Example.** Parakeet writes "Narvis"; the alias maps it to "Jarvis". The owner says "it's
Knightian, not Nightian": `lexicon_correct` stores the alias active at once.

**Tests.** `tests/lexicon/` (9 files). Evidence: `research/notes/lexicon.md`, `design_gloss.md`.
