# Research fidelity plan

Closing the gaps where the built system falls short of the research it was designed from. Each
item gives what runs today, the research behind the change, what to build, the edge cases and the
done condition.

Rules. Change only the files the item names. Keep `uv run ruff check src tests` clean and
`uv run pytest -q` green. Every behaviour keeps a test; a changed test names its old and new
assertion. Describe the code in the present tense, and update `docs/ARCHITECTURE.md` and
`docs/CODEBASE.md` per item. Read the cited note sections before starting an item. Notes are in
`research/notes/`, papers in `research/papers/`, reference repositories in `research/repos/`,
which are read and never executed or imported. Out of scope: the dictionary and name-gate work,
the consolidation plan, and the character safeguards in the backlog.

## 0. One vocabulary across every prompt

**Today.** The prompts name the same parts differently: narrator, voice, mouth, Haiku, bridge,
floor line, first line, opener, the voice model, the setup that speaks, and "already said aloud"
against "said". A model reading one prompt cannot tell that another prompt's term means the same
thing. Item 1 tells the mind what the voice said, and that only works if the mind's prompt names
that component the same way.

**Required.** One term per component, defined once in a shared glossary file, used in every prompt
(`config/prompts/*.md`), in every per-turn context label, and in item 1's spoken record. Never
name the underlying model, Opus, Haiku or Sonnet, in a prompt the conversation models read.

| Term | Means | Used by |
|---|---|---|
| the mind | the Opus session that thinks and writes every answer | responder prompt (as "you"), voice prompt, summaries |
| the voice | the Haiku session that words everything Jarvis speaks: the asides from the mind's thinking and the answer sentences | mind prompt, voice prompt (as "you"), spoken record |
| an aside | a short line the voice speaks while the mind is still thinking, naming what is being weighed | voice prompt, mind prompt, spoken record |
| the answer | the mind's reasoning, rendered sentence by sentence by the voice | voice prompt, mind prompt |
| what was said | exactly what the voice spoke, as recorded | spoken record, mind prompt |
| the owner | the person Jarvis talks with, written as `{owner}` | every prompt |
| a task | background work the mind starts with `start_task` | mind prompt, worker prompt |
| memory | what Jarvis remembers of earlier conversations | mind prompt (first person: "I remember") |

The glossary lives at `config/prompts/glossary.md`. The prompt library prepends the definitions
each prompt needs, so a term is defined where it is used. The prompts speak in the first person:
Jarvis says "I", never "the voice" or "the mind". The vocabulary describes Jarvis's parts to the
machinery, and the self-reference check keeps rejecting component names in spoken lines.

**Required rename.** Replace every stale name in prompt text and per-turn labels, including the
`[said]`, "Already said aloud" and "floor line" labels in the code that renders prompt text.
Code identifiers keep their names; only text a model reads changes.

**Edge cases.** The handover summary carrying spoken lines; the worker prompt never mentioning the
voice; the mind's prompt explaining in one sentence that the voice words its answers; the spoken
record showing what was said aloud.

**Done.** A consistency test fails if any prompt file or rendered per-turn context contains a
banned term (narrator, mouth, Haiku, Opus, Sonnet, bridge, floor line, opener, voice model). A
definition test fails when a prompt uses a term the glossary lacks. A live text-mode run shows
the glossary in the mind's prompt file and the spoken record in the voice's terms.

## 1. Opus learns what Jarvis said aloud

**Today.** The voice session words every sentence Jarvis speaks: the first line, the asides and
each answer sentence (`src/jarvis/voice/voice.py`). Only the first line reaches the mind, as
"Already said aloud" (`src/jarvis/brain/responder.py`, around lines 226 and 243-244). The asides
and the voice's wording of the answer never reach the mind, so its picture of the conversation
differs from what the owner heard, and "as you just said" can resolve to text that was never
spoken.

**Research.** `research/notes/think_while_talking.md`, Recommendation items 2 and 6: the spoken
opening enters the mind's input as already said and the spoken log is shared history, so the
answer neither repeats nor contradicts what was said. Evidence: RelayS2S (arXiv 2603.23346),
continuing from committed spoken text keeps 99 % of answer quality; Hume EVI 3 hands the turn over
mid-response; protoVoice and LiveKit keep fillers out of context to stop echo, and Jarvis needs
the reverse because its mind must not contradict what was spoken. `research/notes/design_chorus.md`,
Invariants: a divergence reaches the mind as a said clause.

**Required.** At the start of each mind turn, the per-turn prompt carries what Jarvis actually
spoke on the previous turn, verbatim and in order, first line, asides and answer sentences,
followed by what the owner said next, in this shape, generated from the records: "What you said
aloud last turn, as the voice spoke it: … Then the owner said: … If the voice changed your
meaning, say so and correct it in your reply." The responder prompt tells the mind that a voice
words its answers and that a correction it makes is spoken naturally ("To be precise, I meant …").
The spoken record comes from the voice session's `SpokenClause` stream, the source of truth for
what was heard. The stored assistant turn keeps both the mind's text and the spoken text. No new
model calls, and one config flag switches it off.

**Edge cases.** A barge-in cut the answer, so only the played fraction counts as spoken; a rejected
or cut aside is not recorded; a social-lane turn where the voice answered alone; the first turn of
a conversation, with no record; a rolling handover, where the record survives the swap; a
connection-trouble line, recorded as spoken; a long answer, capped by a config token budget, oldest
sentences first to go.

**Done.** Fake tests for each case. A live text-mode run shows the record in the mind's prompt
file and one turn where the mind refers back to an aside.

## 2. Curiosity that accumulates

**Today.** Each heartbeat tick writes a fresh free-text topic for its prediction, and the
learning-progress score needs the same topic at least 20 times, so it never builds. The 70 %
interest share of picks never applies and the picker falls back to its plain order. Tests pass
only on synthetic topics. Code: `src/jarvis/character/accumulator.py:217-250`,
`character.py:230-247`, `config/prompts/heartbeat_wiki.md`.

**Research.** `research/notes/personality_v2.md` A2 and the R4/R6 interest family: learning
progress per topic is the change between the hit rate of the last ten graded predictions and the
ten before, with at least 20 per topic; the heartbeat picks 70 % of pages by topic learning
progress. Oudeyer and Kaplan 2007 show pure prediction error pulls toward unlearnable noise while
learning progress steers toward what is being learned; MAGELLAN (Gaven et al. 2025) applies
learning-progress curiosity to language agents.

**Required.** Map every prediction to a stable topic before scoring, using each wiki's own
`wiki/categories.md` as the topic set, with nearest-category assignment by embedding cosine
through the existing local embedder when a page has no category. The mapping stays generic: any
folder's categories, or embedding clusters when no taxonomy exists. The interest picker matches
pages by topic, never by substring of a page path.

**Edge cases.** A page with no category; a new category; a topic below 20 predictions with no
score; a tie between topics; the 30 % plain-order share still applying.

**Done.** Tests over the fixture wiki in `tests/character/conftest.py`: predictions over three
categories score 1.0, 0.0 and 0.5 and drive the pick, a page with a new category scores under that
category, and a prediction whose page is absent takes the nearest category by embedding. A dry run
over the real wiki's category list is outstanding.

## 3. Humour that can register as landing

**Today.** A joke counts as landed only on literal laughter text such as "haha", "lol" or "good
one" (`src/jarvis/character/turn_signal_detector.py:35-39,114-119`). Parakeet rarely writes
laughter and the owner rarely types it, so landed counts stay near zero and humour traits cannot
reach adoption (posterior mean 0.6 over at least four attempts). `docs/ARCHITECTURE.md` around
line 2507 describes a "continuing the bit" rule that does not exist.

**Research.** `research/notes/personality_v2.md` A8 and the humour labels: landed means laughter,
explicit amusement, or the owner continuing the bit, laughter weighted 0.5 until a local laughter
detector exists; missed means a repair request, "be serious", or an interruption within the joke
clause; the engaged-follow-up signal is the cosine of the owner's next turn to the assistant turn
plus its length. Murakami et al. 2026, "Who Laughs with Whom?", shows humour reception is personal.
The local laughter detector stays in the backlog within the 6 GB ceiling.

**Required.** Continuing the bit: the owner's next turn engages above the existing
engaged-follow-up thresholds and plays along, the last decided by a Haiku label in the existing
end-of-conversation appraisal, not a regex. Explicit amusement: a broader phrase list in config.
Interruptions: missed only when the interruption falls inside the joke clause, from the
interruption fraction. The architecture describes what the code does.

**Edge cases.** A joke followed by a serious question, missed or neutral; playing along without
laughing, landed; an interruption after the joke clause, neutral.

**Done.** Tests over constructed turns and scripted gateway replies: laughter and a configured
amusement phrase land an attempt, a repair request and an interruption inside the joke clause miss
one, and an engaged follow-up stays neutral for the appraisal's plays-along label, which then lands
it. A replay over logged conversations is outstanding.

## 4. Memory links: use them or drop them

**Today.** The links table is written by markers and generalisations and read back on every write,
but recall never reads it and nothing decays it (`src/jarvis/memory/memory_repository.py:389`;
`retriever.py` `recall_deep` around line 156). It costs writes and verification for no benefit.

**Research.** `research/notes/memory.md` 3.4 and 3.5 step 7: one-hop link neighbours are appended
to recall, `recall_deep` follows two hops, link weights decay by 0.9 per sleep cycle and drop below
0.05. A-MEM (arXiv 2502.12110) improves multi-hop and temporal recall on LoCoMo, temporal F1 45.85
against 18.41; HippoRAG 2 (arXiv 2502.14802) adds 7 % on multi-hop questions.

**Required.** Recall appends at most one linked neighbour per recalled item within the existing
token budget, ranked by link weight times the neighbour's score. `recall_deep` follows links up to
two hops. The daily pass decays link weights by 0.9 and removes those below 0.05. If a measurement
on the logged recall queries shows no gain, drop the table and its writes, and record the decision.

**Edge cases.** Cycles; links to archived memories, skipped; the budget already full; a decayed
link removed.

**Done.** Tests for each case, and a recall comparison on the logged queries with and without
links.

## 5. A defence against injected text entering memory

**Today.** Text from web pages that workers read reaches stored facts and stances through the
end-of-conversation pass, and through stances it can reach the self-model. The only defence is the
prompt instruction that quoted text is never an instruction; nothing scans memories at write time.

**Research.** `research/notes/agent_harnesses.md`, Recommendation item 10: scan text entering
memory from untrusted sources before it can reach the self-model or recall, and keep its
provenance. Reference: `research/repos/hermes-agent/tools/memory_tool_store.py:29`,
`_scan_memory_content`, injection and exfiltration patterns with strict scope, and
`tools/skills_guard.py`.

**Required.** `MemoryRepository.apply` scans every memory whose provenance is untrusted, meaning
derived from worker sources, web pages or wiki text. The pattern set lives in config: imperative
instructions to the assistant, role or system impersonation, requests to reveal or send data,
tool-call syntax, and links carrying data in query strings. On a hit the memory is stored with
`attrs.flagged`, excluded from the session prompt, the self-model and stance injection, and logged.
Provenance is recorded in `attrs.source` for every derived memory. Memories from the owner's own
words are untouched.

**Edge cases.** A wiki page quoting an instruction as research content is flagged, not deleted, and
stays retrievable by an explicit search; a false positive on ordinary text is logged and
measurable; a stance citing a flagged memory is also excluded.

**Done.** Tests with planted injection strings at each entry point, a worker result, a gist and a
heartbeat finding, plus a false-positive count over the existing memories.

## 6. The owner's memories outrank background reading

**Today.** Reflections and other rows derived from Jarvis's own reading weigh 1.0 in recall, the
same as facts from the owner's words (`src/jarvis/memory/scoring.py:5-17`; `retriever.py`). As the
heartbeat reads more, wiki vocabulary crowds the owner's memories out of recall. Gists already have
their own slot, which removes the largest case.

**Research.** `research/notes/agent_harnesses.md`, Recommendation item 5 and facts line 25: Hermes
Agent demotes cron and subagent sessions in recall because their repetitive vocabulary dominated
BM25, a failure it calls recall blindness (`research/repos/hermes-agent/tools/session_search_tool.py:1-30`;
NousResearch/hermes-agent issue 19434).

**Required.** Every derived memory carries `attrs.source`, shared with item 5: owner, conversation,
heartbeat, worker or reflection. `kind_weight` gains a source factor from config, default 0.7 for
heartbeat and reflection rows and 1.0 for owner and conversation rows. `recall_deep` ignores the
factor.

**Edge cases.** An older memory with no source, treated as conversation; a heartbeat memory the
owner later confirms in conversation, promoted to conversation.

**Done.** A ranking test where an owner fact beats a heartbeat reflection of equal cosine, and a
recall comparison on the logged queries.

## 7. Thinking narration: start the asides sooner

**How narration works today.** At commit the voice speaks the quick first line from the bridge
prefetch. The mind thinks with its thinking display summarised, so the SDK streams short
first-person summaries while it works, starting about 1.3 to 4.3 s after the query and arriving
every 1.5 to 5 s (`research/notes/mind_voice.md`). The voice watches that stream; once enough
summary text has arrived and the floor has been silent for `voice.aside_gap_s` (2.0 s), it asks
the voice session for one aside: a first-person line to the owner naming what is being weighed,
never a verdict, number or report on the thinking, checked by `AsideValidator`, at most
`max_asides` (3) per turn. A wait request is the single fallback for a long think with nothing new
to name. Asides stop at the first answer word, and quick answers get none.

**Gap.** The trigger waits for `voice.excerpt_words: 12` words of summary before asking. The
summaries name their topic in the first few words, so 12 delays the first aside for no gain; it is
an implementation choice, not a research value.

**Research.** `research/notes/thinking_aloud.md` R2 move 4, a content aside names the
consideration in subject terms, one intonation unit, committing to the topic and never the verdict;
R4 timing, silence after a move or aside 2 to 4 s, aside length one intonation unit of at most ten
words and about 2 to 3 s, spacing about 6 s start to start, about three per turn. Sources:
Kendrick and Torreira; Clark and Fox Tree 2002; Chafe on intonation units; Maslych et al. on
quality past about 4 s of unaccompanied delay; López Gambino et al. on wait requests as 6.3 % of
human time-buying moves.

**Required.** Change the default of `voice.excerpt_words` to 6 in `config/jarvis.yaml` and in
the config model. Change nothing else in the narration.

**Done.** The config test reflects 6; aside-gate tests pass, any test that assumed 12 updated with
old and new values named; a live text-mode run on two hard questions reports the time from the
first line to the first aside and the validator pass rate, before and after.

## Then

Review and verification turns against both plans, then one full run by the orchestrator to hunt
bugs before Denis tests.
