# lexicon: the owner's words

**Owns.** `Lexicon(folder, config, ordinary)`: the shipped `config/lexicon.yaml`, the owner's
`data/lexicon.yaml` (same format) and `data/lexicon_known.txt` (protected spellings, one a line).
`LexiconFile` reads the YAML entry by entry and appends to it; `LexiconMatcher` corrects each final
transcript and the wake word reads it; `PhoneticKey`; `OrdinaryWords`. `correct_now` is the
owner's correction of a misheard word; `add_name` holds his name and its words as terms.

**Contract.** `lexicon.yaml` is his: a correction is an appended entry (fsynced), and every byte
above it stays. Entries of one term add up; of two that disagree about a spelling the later wins,
and `blocked` wins within one entry; his file reads after the shipped one. A term is protected and
a fuzzy target, a known spelling protected only, a blocked form stays as heard, an alias maps at
cost 0. A term is one term in any case, spacing and accents, and two that differ in a digit or a
sign are two; heard forms compare by `PhoneticKey.spelling`, the letters the matcher hears. Terms
of one spelling key (GPT-4, GPT-5) are one fuzzy target, the later one, and the bare key stays as
heard. A wrong entry is left out and held in
`faults` with file and line; `app` shows each at start. A file that is no list takes no entry and
`correct_now` says why. A correction of a term drops its `lexicon_known.txt` line.

**Sources.** `word_sources` reads `/usr/share/dict/words` and the Parakeet vocabulary when each
exists; a missing file contributes no words and logs one INFO line.

**Decisions.** D-021 greedy decoding plus a post-hoc matcher (101 of 126 terms right, 0 wrong);
D-051 the owner's repeat activates an alias at once; D-211 no fillers in the lexicon; D-585 files; D-589 his file
is appended to; D-593 digits and signs make a term.

**Example.** Parakeet writes "Narvis"; the alias maps it to "Jarvis". The owner says "it's
Knightian, not Nightian": `lexicon_correct` appends the alias to `data/lexicon.yaml` at once.

**Tests.** `tests/lexicon/`. Evidence: `research/notes/lexicon.md`, `design_gloss.md`.
