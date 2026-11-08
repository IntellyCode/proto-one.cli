# Consolidation plan

The same behaviour from fewer mechanisms. Where two mechanisms serve the same end goal, one
serves both. A merge is acceptable only if Jarvis stays as fast and as capable on the live
conversation path. Small behaviour differences are acceptable where an item says so.

Rules for every item. Change only the files the item names. Keep `uv run ruff check src tests`
clean and `uv run pytest -q` green. Every behaviour keeps a test; when a test moves or merges it
names the old assertion and the new one. Report the measured lines removed with
`git diff --numstat`. Describe the code in the present tense in docstrings and docs, and update
`docs/ARCHITECTURE.md` and `docs/CODEBASE.md` for each merge. Do the items one at a time, in this
order, and verify each before starting the next.

Out of scope throughout: the dictionary and name-gate work, and everything under
`src/jarvis/character/character.py` and `src/jarvis/character/accumulator.py`.

## 1. One similarity search

**Today.** The retriever holds near-identical SQL searches, `_search`, `_gist_search` and
`_related_search`, each with its own ranking loop; `neighbours` is a fourth.
`brain/relevance_floor.py`, 62 lines, re-embeds every recalled text on every turn to compute a
cosine the search already computed.

**Required.** One `Retriever.search(text, *, with_bm25)` returning each memory with its cosine
and the ranking, with recall, gists, related and `neighbours` built on it. The recalled item
carries the cosine the search produced. `RelevanceFloor` reads that cosine and makes no embedding
call for recalled items. Turn items and stance matching keep what they do; stance matching keeps
its embedding path because it takes raw texts.

**Edge cases.** Every existing recall test (ordering, kind filters, archived exclusion, the gist
budget, the relevance threshold); an item exactly at the floor; an empty store; the bm25 and
vector ranks combined as they are today.

**Done.** All retriever and relevance-floor tests pass or are mapped to the merged method with
old and new assertions named; a measurement shows context assembly making one fewer embedding
call per turn and reports its time per turn before and after, in `research/notes/recall_merge.md`.

## 2. One ask-Claude-once call

**Today.** About fourteen one-shot calls repeat the same steps: create the working folder,
`gateway.open(role, effort, job_id, system_prompt, cwd, max_turns=1, max_budget_usd=...)`,
`session.text(...)`, then close in a `try/finally`. Examples are
`character/portrait_pass.py:84-92`, `workers/escalation_runner.py`, the passes under `sleep/` and
`lessons/`, the lexicon curator, `brain/conversation_summarizer.py` and
`heartbeat/wiki_read_tick.py`.

**Required.** `ClaudeGateway.ask_once(role, prompt, system_prompt, cwd, max_budget_usd, **opts)
-> (text, RunResult)`. It creates the folder, opens, asks and always closes, on success, on an
exception, on cancellation and on `UsagePausedError`. Every one-shot pass calls it. Long-lived
sessions keep their own: the voice session, the bridge and task workers. Delete the unused
stateless helper it replaces. Make `allows` variadic, `allows(*roles)`, in the same edit.

**Edge cases.** The session raising; the session cancelled; `UsagePausedError`, where close still
runs and the error passes on; the budget cap reached; a pass that sets extra options such as
thinking or confinement, which pass through untouched.

**Done.** Each converted call site runs on the fake gateway; the gateway test covers close on
error and on cancellation; the SDK session invariants hold for every converted role (strict MCP,
empty setting sources, no session persistence, absolute paths, confinement).

## 3. One sentence verifier

**Today.** `sleep/`'s sentence check and `character/revision_verifier.py` (75 lines) are the same
Haiku verifier session: role `verifier`, `max_turns=1`, JSON verdicts, and a missing verdict read
as unsupported.

**Required.** One `SentenceCheck(ask_once)` used by both, taking the rule, the items and the job
id. The revision check passes its revision texts as items, the constitution plus cited evidence as
context, and its own rule prompt. Leave `character/` logic unchanged apart from the call site.

**Edge cases.** A missing verdict; malformed JSON; every item supported; the verifier failing,
which keeps today's behaviour in each caller.

**Done.** Both callers' tests pass on a fake gateway; one class remains.

## 4. One drain loop

**Today.** `app/jarvis_app.py` and `sleep/maintenance_runner.py:141-146,194-199` each define
`_drain_end` and `_attempt`.

**Required.** One `drain_end()` on the maintenance jobs object, used by the end tier, the long and
daily job, and at shutdown; one shared `_attempt` helper.

**Edge cases.** A job raising while the others still run; shutdown during a drain.

**Done.** Both call sites use it, the existing drain tests pass, and a test pins one job raising
while the others complete.

## 5. Task status rendered live

**Today.** A long-tier verifier corrects stale task-status sentences in stored episodes: it
spans `sleep/episode_reconciler.py` (172 lines), `sleep/task_state_guard.py` (38 lines),
`TASK_STATE_RULE`, and the task-state half of `sleep/sleep_agent.py:349-390` with its corrected
sentences.

**Required.** Stored episodes carry no task-status sentences: the ingest prompt forbids them and
the guard stops them entering. The context assembler renders each episode's task status live from
the task records, through the same place `[finished]` lines render today. Remove the reconciler
and the guard. Existing episodes holding task-status sentences get one cleanup, in the migration
path or a one-time pass; choose one and record it.

**Edge cases.** A task finished after the conversation ended; a task still running; a cancelled
task; an episode with no tasks; an old episode saying "still open" for a finished task, the
original day-one bug, which must render correctly.

**Done.** A test reproducing the day-one bug passes through the live render, and the long tier no
longer runs the reconciler.

## 6. One duplicate-fact check

**Today.** `sleep/fact_deduper.py` runs in the long tier and repeats the neighbour decision ingest
already makes in `sleep/sleep_agent.py:21...` with its own prompt and decision schema.

**Required.** Ingest also compares the drafts of one batch against each other. Ingest keeps its
neighbour comparison against stored memories, including another conversation's own commit, which
it already does because conversations ingest one at a time. Remove the deduper, its prompt and its
long-tier registration. Keep ingest's 0.8 cosine threshold.

**Edge cases.** Two near-identical facts from one conversation; a fact matching one from another
conversation; two different facts above the threshold, which the decision keeps apart.

**Done.** The intra-batch comparison is tested, the long tier no longer runs the deduper, and the
dedup config keys are gone.

## 7. One handover routine for the two long-lived sessions

**Today.** `brain/responder.py:317-435` and `voice/voice_session.py:150-252` each implement
`_watch`, `_hand_over`, a cut by `carry_verbatim` and a summarise-then-open, near-identical in
both.

**Required.** One `RollingHandover` owning the token watch at `handover_at` and `force_at`, the
cut by `carry_verbatim`, the summarise-then-open sequence, and a bounded retry with backoff. It
takes an open-session callback and an optional priming step. The responder keeps its catch-up
behaviour through the callback; the voice session keeps its line filtering through the callback.
One copy of the cut remains.

The correction plan's voice-session work belongs here: measure a full voice session's cost to the
handover and record it, and set `voice.max_budget_usd` to at least ten times that per D-040; treat
a budget error as "hand over now" and retry the sentence; bound the handover retries, which today
clear `_tried` and re-run the summariser on every reply; seed a reconnected session with the
carried lines, which today pass `[]`; and take the session inside the lock in `word()`, so a
handover cannot hand it a closing session.

**Edge cases.** A handover at the threshold; the forced handover; the summary failing twice; a turn
arriving during a handover; priming failing; two `word()` calls during a handover; usage paused
then resumed mid-conversation; the budget error path.

**Done.** Both sessions' handover tests run through the shared class, one copy of the cut remains,
and the measured cost and new cap are in `docs/DECISIONS.md`.

## 8. One source for filler and hold words

**Today.** Five copies: `config/jarvis.yaml` holds two lists, `brain/bridge_validator.py:14`
holds `FILLERS`, `turns/pause_replay.py` holds its own set, and the lexicon holds its fillers.

**Required.** One `words:` configuration section with named lists: filler, conjunction,
preposition, acknowledgment. Each user keeps its own purpose. The pause-replay set is filler plus
conjunction, built from the shared lists. No hardcoded word list remains in code.

**Edge cases.** The end-of-turn hold on "um" and "and"; the bridge rejecting "uhh"; the lexicon
excluding filler windows.

**Done.** No hardcoded list remains, and every user's tests pass.

## 9. One token-to-word grouping

**Today.** `audio/words.py:words_from_tokens` and `brain/hearing_notes.py` group Parakeet tokens
into words with slightly different rules. A third copy in `audio/name_gate.py` belongs to the
dictionary work and is out of scope.

**Required.** `Word` gains a confidence, the mean of its tokens'. `words_from_tokens` is the
single grouper. Hearing notes read it and filter by confidence. Settle the punctuation question,
record the rule in the docstring: a punctuation token never opens a word. `turns/token_classifier.py`
keeps working on joined text.

**Edge cases.** A punctuation token after a word; a multi-token word; whitespace-only tokens; a
token with zero confidence deciding the word's confidence.

**Done.** One grouper, hearing notes read it, the hearing-repair tests pass or are mapped with old
and new assertions named.

## 10. Smaller tidy-ups

The spoken-line validators in `brain/bridge_validator.py`: one shared word tokenizer, and
`valid_request` folded into the aside check, with the bridge-specific rules kept separate. Aside
rules are never applied to bridge openers, because that would reject more first lines. The word
tokenizers in `turns/barge_in_detector.py` and `turns/backchannel_guard.py` become one. Spend
tracking: the UI reads today's spend from the budget ledger, and the per-run SQL sums go, but only
if the ledger keeps the configured-timezone day boundary; otherwise skip this item and report why.
Docs: fix the `ProposalGate` docstring, which lists worker result and failure separately while the
code merges them.

## Deliberately not merged

These were evaluated and stay apart: end-of-conversation passes (sleep ingest, lessons capture and
character appraisal remain three jobs); the bridge and the wait request; interruption and
backchannel detection; the three revision tables; the gist refresh detectors; the forgetting
policies; the day summary; proposal delivery from the commit sequence; the pacing loops; the usage
gate beside the budget ledger.

## Suspended

The character safeguard simplification, replacing the roughly 700 lines guarding weekly trait
changes with one Haiku check against the constitution and its cited evidence, a weekly
sycophancy probe from a fixed set of questions and prompts, and a trend readout with a rollback
through `Character.revert`, is suspended by Denis until it can be tested properly. Sycophancy is
the drift the owner is least able to see in his own assistant, so it needs its own measurement
before it ships.
