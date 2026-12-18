# voice: reply text into spoken clauses

**Owns.** `Voice` (66 lines): reads each `AnswerUnit` of System 1 with `ReplyReader` and yields
one `SpokenClause` per sentence on the answer lane, each with its speech id; keeps the humour tags
and logs the time to the first clause.

**Contract.** `ClauseSpeakerPort` (`speak`, `last_humour_types`).

**Decisions.** D-067 output reaches the speaker whole.

**Complexity leak.** A thin layer over `signals.ReplyReader` (Ousterhout: a pass-through module);
a candidate to fold into `speech` or `signals`.

**Tests.** `tests/voice/` (3 files).
