# lexicon: the owner's words

**Owns.** `Lexicon(folder, config, ordinary)`: the shipped `config/lexicon.yaml`, the owner's
`data/lexicon.yaml` (same format) and `data/lexicon_known.txt` (protected spellings, one a line).
`LexiconFile` reads and writes the YAML; `LexiconMatcher` corrects each final transcript and the
wake word reads it; `PhoneticKey`; `OrdinaryWords`. `correct_now` is the owner's correction of a
misheard word; `add_name` holds his name and its words as terms.

**Contract.** His files load after the shipped one, so his word wins. A term is protected and a
fuzzy target, a known spelling protected only, a blocked form stays as heard, an alias maps at cost
0. A change writes his files atomically and reloads the matcher.

**Sources.** `word_sources` reads `/usr/share/dict/words` and the Parakeet vocabulary when each
exists; a missing file contributes no words and logs one INFO line.

**Decisions.** D-021 greedy decoding plus a post-hoc matcher (101 of 126 terms right, 0 wrong);
D-051 the owner's repeat activates an alias at once; D-211 no fillers in the lexicon; D-585 files.

**Example.** Parakeet writes "Narvis"; the alias maps it to "Jarvis". The owner says "it's
Knightian, not Nightian": `lexicon_correct` writes the alias to `data/lexicon.yaml` at once.

**Tests.** `tests/lexicon/`. Evidence: `research/notes/lexicon.md`, `design_gloss.md`.
