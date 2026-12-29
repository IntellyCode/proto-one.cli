# sdk: every Claude session

**Owns.** `ClaudeGateway`, one opener for each kind of session (`open_mind` for System 1,
`open_agent` for an agent, `ask_once` for one question, with read tools when given a toolset), `ClientFactory` (what every session holds
in common), `SdkSession` (query,
interrupt, `point`/`steps`: the rewind point after the latest completed step), the hooks
(`FolderPolicyHook` asks `Access` about each file-tool target, `CommitGateHook` holds System 1's
tool calls until its turn commits, `ToolFence`, `ChromeHook`), `SessionFiles`, `PromptEcho`, `UsageGate`,
metering into `sdk_runs`.

**Paths.** The rules live in `Access` ([tools](tools.md)). A session opened with a `settings` path
gets its `access.cli_rules()` written there (mode 0o600) at every open, and the folder-policy hook.
`access` is the run's unless the opening names its own.

**One question with a toolset.** `ask_once(..., reading=Reading(toolset, access, settings_dir),
timeout_s=)` opens a session holding `Read`, `Glob`, `Grep` and the toolset's `LOOK` tools, in `dontAsk`, the
same under `safe` and `auto`. Its settings file is `<settings_dir>/<job_id>.settings.json`, so
sessions side by side each write their own. `timeout_s` raises `TimeoutError` naming the role and
closes the session. A spent limit met by a role in `OWN_LIMIT_ROLES` (`interpretation`) leaves
the other sessions admitted.

**Invariants.** Every session opens through `ClientFactory` with
`strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `--no-session-persistence` for every
kind but System 1 (its transcript persists for forks and rewinds, one on disk, D-492, D-508) and
the agents (resume, D-505), absolute paths for prompt and cwd, `FolderPolicyHook` on file tools.
`claude.permissions` is read in `ClaudeGateway` alone: under `safe` (shipped) sessions hold no
shell, file write or tool above `LOOK`, and Chrome and external MCP servers stay closed; under
`auto` System 1 opens in auto permission mode with Claude Code's default tools, `LOOK` and `CHANGE`
tools approved, `JUDGED` and `SEND` tools judged by the classifier. `LONG_WORK_TOOLS` (subagents, workflows, scheduling,
monitors, worktrees, cross-session messaging) are disallowed for System 1 and agents.

**Connection trouble.** An unreachable API ends a query with an error result, which `SdkSession`
raises as `ConnectionTroubleError`. System 1 asks with `claude.request_timeout_s` and
`claude.request_retries`, so its trouble line follows within seconds. A result reports the
session's running cost; each run records the rise.

**Roles** (`claude.roles`). `responder` Sonnet medium; `summary` Sonnet low (handover); `memory`
Sonnet medium (the reflector); `exchange` Haiku low; `probe` Haiku low (usage); an agent runs
`agents.model`; `interpretation` Opus (experimental). Caps are runaway guards (D-040).

**Usage gate.** Every opening asks it. An `interpretation` session reports nothing to it: an Opus
limit leaves the gate open for the other roles, and the session's query raises `UsagePausedError`
with the limit's own line.

**Example.** A barge-in at step 3 of a reply: `SdkSession.steps` lists step 1 (speak played),
step 2 (`calendar_events` answered); `kept_point` is step 2's tool result; the next query resumes a
fork at that uuid (`resume_session_at`, ~0.35 s, cache survives, `r12_rewind.md`).

**Decisions in force.** D-012, D-016, D-039 handover, D-040 caps, D-111 settings file, D-275 one
access rule, D-466 any model id, D-479 one read boundary, D-492, D-504,
D-508, D-526 one-way tools reach the classifier, D-544 alwaysLoad tools, D-569, D-570 rewind points,
D-580 the act of a tool.

**SDK facts measured.** Interrupt keeps completed tool_use/result pairs and drops a partial call
(`speak_study_interrupt.md`); messages sent during a tool call join the same turn (`r11_ko_sdk.md`);
a PreToolUse hook can hold a call 75 s (`r12_listening.md`); the skill listing arrives once
(`r12_attachments.md`).

**Mistakes made here.** Three rounds of glob-pattern credential code while Bash stayed open
(round 7): the credential rule is a principle in the enclave, enforcement proportionate. A narrower
test root produced a second read boundary (round 10): one boundary for every tool.

**Leak.** `ChromeHook` is a Mac/browser concern inside the session layer. Chrome is parked: the
extension reported "not connected" (likely sign-in pairing); fix or remove is Denis's call.

**Tests.** `tests/sdk/`; `tests/fakes/fake_gateway.py`. Evidence:
`claude_agent_sdk.md`, `sdk_cost.md`, `r11_fast_replies.md` (models and thinking),
`r13_chrome.md` (the Chrome trace), `r14_context_and_thinking.md`, `r12_models.md`.
