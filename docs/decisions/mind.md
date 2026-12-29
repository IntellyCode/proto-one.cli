# Decisions: System 1: session, gateway, caps, skills

- One session is the conversation, handed over at 500,000 tokens (D-039, D-533).
- Sessions use the owner's login, hold no claude.ai connectors and keep one transcript on disk
  (D-012, D-016, D-508).
- Every cap is a runaway guard sized from measured costs (D-040).

## D-012 The Claude CLI uses the owner's login
**Status:** accepted, 2026-11-06, orchestrator.
**Decision:** `claude.config_dir` unset: sessions use the owner's existing Claude login and
`~/.claude/projects/`. Stateless roles set `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`. Keychain stays
untouched.
**Why:** a config folder under `data/` needs a new login, which creates a Keychain item.
`claude.config_dir` names one for an owner who logs in there himself.

## D-016 claude.ai connectors stay out of every session
**Status:** accepted, 2026-11-07, orchestrator.
**Decision:** every session sets `strict_mcp_config=True` and
`ENABLE_CLAUDEAI_MCP_SERVERS=false`.
**Why:** the claude.ai connectors cost about 41.6k tokens per session, broke the cache on the
second call and put mail tools in reach. Measured: a Sonnet wiki read fell from $0.21 to $0.022.
**Dropped:** loading them and denying their tools by allowlist.

## D-039 Rolling context window for System 1
**Status:** accepted, 2026-11-07, Denis; confirmed by measurement.
**Amended by:** D-533.
**Decision:** auto-compaction off (`DISABLE_AUTO_COMPACT=1`). At 500,000 tokens
(`responder.handover_at`) a background handover seeds a new session with a summary of everything
before the last 128,000 tokens (`responder.carry_verbatim`) plus those tokens verbatim, swapped in
at a turn boundary; a forced handover at 800,000 (`responder.force_at`). The conversation lasts as
long as the session (D-533).
**Why:** Denis's numbers: deep conversations need room. The CLI's own compaction runs inside the
live query and freezes the voice. Measured with a warm cache (`research/notes/context_growth.md`):
first words in 1.1 s at 156k, 1.4 s at 318k, 2.0 s at 730k tokens; a cold first reply takes 3 to
13 s, so the handover primes the new session with one query before the swap.
**Dropped:** a handover at 200,000 carrying 40,000; a 10-minute reset between conversations (D-533).

## D-040 Cost caps are runaway guards sized from measured costs
**Status:** accepted, 2026-11-07, Denis.
**Amended by:** D-583.
**Decision:** every cap is a runaway guard sized from measured costs. A per-session
`max_budget_usd` is at least 10 times the highest measured normal cost (floor $0.50). The daily
cap per role (at least 20 times a heavy normal day) is removed (D-583); the per-session cap stays.
**Why:** Claude usage is part of the subscription; a cap a normal session reaches cuts real work
off mid-write.
**Answers:** caps set from wishes stopped normal work ($0.05 caps against $0.084 measured calls).
The same holds for counts: a cap is a guard, and the prompt says how much a task deserves (D-511).

## D-466 A role runs on any Claude model id
**Status:** accepted, 2026-11-22, Denis.
**Decision:** `claude.roles.*` takes `haiku`, `sonnet`, `opus` or a full model id; shipped defaults
stay `sonnet`. `responder.thinking` is `adaptive` or `disabled`.
**Why:** measured for System 1 (`research/notes/r11_fast_replies.md`): Sonnet 5 without thinking
answers in 1.04-1.15 s median against 2.46-4.20 s for Sonnet 5.5 adaptive, with more lost
referents and one call to a missing tool.

## D-483 The owner's skills and external MCP servers reach System 1
**Status:** accepted, 2026-11-26.
**Amended by:** D-522, D-580, D-584.

**Decision:** the responder session loads `Skills.plugins()`, the plugin root
`skills.owner_plugin_dir`, for System 1 and its subagents. The owner's Claude Code skills reach it
through a plugin folder that holds one link, `skills`, to `~/.claude/skills`, so the session loads
that skills folder and nothing else from `~/.claude`. **(the owner's plugin is `data/plugin` or the
root he names, D-522)** Sessions run with
`CLAUDE_CODE_DISABLE_ATTACHMENTS=1`, so the CLI's skill listing is absent; the session prompt
carries "## Your skills" instead: one `plugins:<name>: <description>` line per skill, read from the
front matter of each `SKILL.md`, written at session start and after the handover.
`responder.mcp_servers` are served beside
`jarvis` by name (Fusion 360's add-in as `{type: http, url: http://127.0.0.1:27182/mcp}`, set in
`config/local.yaml`); `safe` mode allows each server rule `mcp__<name>`, **(under `safe` external
MCP servers stay closed, D-580)** and under `auto` the
permission classifier judges each call.

**Why:** the memory pass writes its skills into `~/.claude/skills`, and the owner's own tools are
Jarvis's tools. Measured: a session whose HTTP server refuses connection opens in 0.5 s, reports
the server as `failed` and answers.

## D-508 System 1 keeps one session transcript on disk
**Status:** accepted, 2026-11-26. Amends D-492.
**Amends:** D-492.
**Amended by:** D-509, D-510, D-533, D-573.

**Decision:** each `ResponderSession` takes a UUID at construction and opens its CLI process with
`--session-id` (a fork under `--fork-session` carries its own), so its transcript is
`<config dir>/projects/<sanitized cwd>/<session id>.jsonl`. `SessionFiles` (`sdk/session_files.py`)
deletes a session's file and sibling folder by id inside the project folder of System 1's own
cwd, and logs one INFO line per deletion. `ResponderSession.discard()` closes the session and
deletes its transcript. The transcript goes when a fork switch retires the old session, **(it stays
until a query starts on the new session, D-509)** when a
fork is discarded, when the 500k handover replaces a session (after the summary pass) or a failed
attempt closes its candidate, when a conversation end rotates the session, and after a usage-limit
drop. `Responder.start` clears every transcript in the project folder before the first session
opens. **(a restored reload keeps its own, D-510)** `Responder.close` closes the live session and
keeps its transcript; the app deletes it
through `delete_transcripts()` after the conversation end has run the handover summary and the
memory pass. `Agents.delete` deletes the deleted agent's transcript by its session id in the
agents' project folder; a stopped or idle agent keeps its transcript for `resume`. The turn log
and memory hold what lasts; the summary pass, the memory pass and the start catch-up read turn
lines and open fresh sessions, and nothing else reads System 1's transcripts.

## D-515 Every System 1 tool call records its action
**Status:** accepted, 2026-11-27. Amends D-514.
**Amends:** D-514.

**Decision:** `ResponderSession` pairs each built-in tool call in the stream (WebSearch, WebFetch,
Bash, Read, Glob, Grep, Skill, ToolSearch, Write, Edit, NotebookEdit; the calls of System 1
itself, `agent` None) with its `ToolOutcome` by `tool_use_id` and passes name, input and result to
`Responder.record_action`. The `mcp__jarvis__` tools keep recording through the `JarvisTools`
callback, so their results read as before. `record_action` flattens and bounds every result alike.

## D-521 A resumed session skips the warm-up
**Status:** accepted, 2026-11-27.

**Decision:**
- `responder.warm_at_start` sends the warm-up query when the first session is fresh; a session
  resumed from a restored point (D-510, D-512) is warm and receives none, so the warm-up never
  enters System 1's history after a reload.
- The rewind of a listening reply keeps the D-492 rules.

## D-533 The conversation lasts as long as System 1's session
**Status:** accepted, 2026-11-29. Supersedes D-007; amends D-081, D-162 and D-508.
**Amends:** D-007, D-039, D-081, D-162, D-508.

**Decision:** when a conversation ends.

**Chosen option:** System 1's session and the conversation live from the first touch of a run
until shutdown or the 500k handover. `Responder` publishes `SessionHandedOver` as each handover
swaps in its session, and `ConversationClock.run` ends the conversation there; shutdown ends it
through `clock.end()`; the next touch opens the next conversation. The responder keeps its
session across every conversation boundary and reads `ConversationStarted` and
`ConversationEnded` for the conversation id alone. Off the record lasts until the owner switches
back or the conversation ends at shutdown or a handover. A reload restores the conversation
whenever the reload file is at most an hour old (`reload_store.MAX_AGE_S`).

**Reason:** the summary carry-over D-007 relied on is gone, and the 500k handover bounds the
session's history; Denis's decision of 2026-11-29.

## D-544 The always-loaded tools carry the SDK's alwaysLoad flag
**Status:** accepted, 2026-12-02.
**Amends:** D-478.
**Amended by:** D-584.

**Decision:** `responder.always_loaded` names the `jarvis` tools whose schemas load with every
System 1 session; the rest of the tools load through `ToolSearch`.

**Chosen option:** `JarvisTools.server()` sets `_meta["anthropic/alwaysLoad"] = True` on the `Tool`
objects the SDK built for the listed names. It reads them from the server's `tools/list` handler
(`instance._request_handlers["tools/list"]`), since the SDK exposes no public route to `_meta` for
an in-process tool. A listed name served by no tool in the run is logged at DEBUG and skipped, so
a switch that removes a tool (`mute` without a listening port, the Safari tools with Safari off)
leaves the shipped list valid. The shipped list is `mute`, `chime`, `lexicon_correct`,
`hold_intention`, `drop_intention` and the 14 `safari_*` tools. **(the list is the constant
`ALWAYS_LOADED` in `brain/brain.py`, D-584: it also holds `speak`, `reload` and `recall_thread`)**

**Why:** these tools load with every session, so System 1 calls them without a `ToolSearch` round
trip. The reach pins SDK 0.2.179 **(the project pins 0.2.190 today)** in
`tests/brain/test_jarvis_tools.py`; an SDK upgrade fails that test.
