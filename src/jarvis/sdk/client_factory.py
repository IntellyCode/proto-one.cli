from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, McpSdkServerConfig
from claude_agent_sdk.types import ToolsPreset
from loguru import logger

from jarvis.config.claude_config import ClaudeConfig
from jarvis.contracts.literals import Effort, Role, Thinking
from jarvis.sdk.chrome_hook import ChromeHook
from jarvis.sdk.commit_gate_hook import CommitGateHook
from jarvis.sdk.folder_policy_hook import FolderPolicyHook
from jarvis.sdk.tool_fence import ToolFence

DISALLOWED_TOOLS = ["Write", "Edit", "Bash", "NotebookEdit"]
DEFAULT_TOOLS: ToolsPreset = {"type": "preset", "preset": "claude_code"}
LONG_WORK_TOOLS = [
    "Agent",
    "Artifact",
    "ArtifactComments",
    "ArtifactData",
    "Workflow",
    "ReportFindings",
    "ListAgents",
    "SendMessage",
    "TaskOutput",
    "TaskStop",
    "KillShell",
    "BashOutput",
    "Monitor",
    "ScheduleWakeup",
    "CronCreate",
    "CronDelete",
    "CronList",
    "PushNotification",
    "RemoteTrigger",
    "EnterWorktree",
    "ExitWorktree",
    "DesignSync",
]
MAX_BUFFER_SIZE = 16 * 1024 * 1024
MIND_ROLE: Role = "responder"
LIVE_ROLES: tuple[Role, ...] = (MIND_ROLE,)
AGENT_ROLE: Role = "agent"
PERSISTENT_ROLES: tuple[Role, ...] = (MIND_ROLE, AGENT_ROLE)
WORKING_ROLES: tuple[Role, ...] = (MIND_ROLE, AGENT_ROLE)
CHROME_TOOLS = "mcp__claude-in-chrome"
ENTRYPOINT = "sdk-py-jarvis"
COMMIT_WAIT_S = 600.0


class ClientFactory:
    """Builds the `ClaudeAgentOptions` of every Jarvis client.

    Every option set carries `strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS="false"` in
    the env, a file-form system prompt, the model alias of the role from `ClaudeConfig.roles` or
    the `model` given, a 16 MiB `max_buffer_size`, the project settings off
    (`setting_sources=[]`) and `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` in the env. The `responder`
    role persists its session transcript; every other role carries the flag
    `--no-session-persistence` and `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` in the env; the `agent`
    role persists its transcript too. `rewind` opens the session as a fork of a persisted
    session, resumed up to one message of it; `resume` reopens a persisted session under its own
    id.

    The `agent` role always opens at `permission_mode="auto"` with `tools` as its built-ins; its
    `disallowed_tools` hold `Write`, `Edit` and `NotebookEdit` unless `writes` is set, which
    makes them part of its tools; `Bash` stays available to it.

    The `responder` and `agent` roles (`WORKING_ROLES`) disallow `LONG_WORK_TOOLS` in every
    permission mode: the CLI's tools for long work apart from the owner (sub-agents, artifacts,
    workflows, scheduling, monitors, notifications, worktrees, cross-session messaging).

    With `ClaudeConfig.permissions == "auto"`, the `responder` role opens at
    `permission_mode="auto"` with the Claude Code default tool preset (`DEFAULT_TOOLS`) as its
    built-in tools. A read-only auto session (`writes=False`) disallows the four mutating
    built-ins. In auto mode `allowed_tools` holds the `Read`, `Glob`, `Grep`, `ToolSearch` and
    `Skill` entries of `tools` plus the MCP names outside `judged_tools`, so every other call and
    each judged tool's call reaches the permission classifier. Every other session opens at
    `permission_mode="dontAsk"` with `tools` as its built-ins, allows all of `tools` and the MCP
    names, and lists the four mutating built-ins in `disallowed_tools`.

    `fenced_tools` names tools the session may never call; a `PreToolUse` hook (`ToolFence`)
    denies them under every MCP server.

    Every session opened with `read_roots` carries the folder-policy hook, which bounds reads,
    writes and credential paths for the file tools. `settings` names the settings file that holds
    the session's deny rules; `add_dirs` carries `write_roots` to the CLI.

    The `env` of the live role (`LIVE_ROLES`: the mind, the speaking path) carries
    `API_TIMEOUT_MS` and `CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS` set to
    `ClaudeConfig.request_timeout_s` in milliseconds and `CLAUDE_CODE_MAX_RETRIES` set to
    `ClaudeConfig.request_retries`; the CLI ends a request to an unreachable API with an error
    result once the timeouts elapse. Every other role runs with the CLI's defaults for these
    three variables.

    Every session forwards its sub-agents' text as messages and sets
    `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, so the CLI runs no background task, monitor,
    scheduled wakeup or cron job; a sub-agent launched through the `Agent` tool runs to its report
    inside the launching call.

    `mcp_servers` are served beside `jarvis` under their own names,
    and in `safe` mode each server rule `mcp__<name>` is allowed.

    Thinking, when on, leaves `display` unset for every role.

    `chrome` starts the session with the Claude in Chrome integration (`extra_args["chrome"]`)
    and, in `safe` mode, allows the server rule `mcp__claude-in-chrome`; in `auto` mode the
    permission classifier judges each browser call and the rule stays out of `allowed_tools`.
    Chrome opens through `ChromeHook` on the first browser call.

    `gate` adds the `CommitGateHook`: every tool call of the session other than `speak` and
    `ToolSearch` waits for `gate()`, up to `COMMIT_WAIT_S` seconds, and a False answer denies it.
    """

    def __init__(self, config: ClaudeConfig):
        self._config = config

    def options(
        self,
        role: Role,
        effort: Effort,
        *,
        model: str | None = None,
        system_prompt: Path,
        cwd: Path,
        tools: Sequence[str] = (),
        mcp: McpSdkServerConfig | None = None,
        mcp_tools: Sequence[str] = (),
        judged_tools: Sequence[str] = (),
        prompt_context: Callable[[], Awaitable[str]] | None = None,
        read_roots: list[Path] | None = None,
        write_roots: Sequence[Path] = (),
        add_dirs: Sequence[Path] = (),
        deny: Sequence[str] = (),
        settings: Path | None = None,
        writes: bool = False,
        chrome: Callable[[], Awaitable[bool]] | None = None,
        gate: Callable[[], Awaitable[bool]] | None = None,
        replay: bool = False,
        max_budget_usd: float | None = None,
        partial: bool = False,
        thinking: Thinking | None = None,
        auto_compact: bool = True,
        tool_search: bool = False,
        plugins: Sequence[Path] = (),
        mcp_servers: Mapping[str, dict[str, Any]] | None = None,
        rewind: tuple[str, str] | None = None,
        resume: str | None = None,
        session_id: str | None = None,
        fenced_tools: Sequence[str] = (),
    ) -> ClaudeAgentOptions:
        """Returns the options of one client.

        Args:
            role: The role, which selects the model alias.
            effort: The effort level, fixed for the client's lifetime.
            model: The model alias of this client; None uses the role's alias from
                `ClaudeConfig.roles`.
            system_prompt: The absolute path of the file holding the system prompt.
            cwd: The absolute working directory of the CLI process.
            tools: The built-in tools allowed; outside auto mode also the session's built-ins.
            mcp: The in-process MCP server registered as `jarvis`.
            mcp_tools: The tool names of `mcp`, allowed as `mcp__jarvis__<name>`.
            judged_tools: The names in `mcp_tools` the permission classifier judges; under `auto`
                they stay out of `allowed_tools`, and under `safe` they are allowed.
            prompt_context: Returns the `additionalContext` of each `UserPromptSubmit`.
            read_roots: The roots the file tools read from; `None` opens the session without the
                folder-policy hook.
            write_roots: The folders the file tools write to, passed to `add_dirs`.
            add_dirs: Further folders the CLI process reads beside `cwd`.
            deny: The credential patterns the folder-policy hook denies.
            settings: The settings file that holds the session's deny rules.
            writes: Whether the auto session holds the mutating built-ins.
            chrome: The readiness check that opens Chrome on the first browser call; None opens
                the session without the browser.
            replay: Whether the CLI echoes each query when it takes it up.
            max_budget_usd: The USD cap of the client.
            partial: Whether text streams as `StreamEvent` deltas.
            thinking: The thinking mode, sent as the SDK `thinking` option; `None` uses the CLI
                default.
            auto_compact: Whether the CLI compacts the conversation near its window; False sets
                `DISABLE_AUTO_COMPACT=1` in the env.
            tool_search: Whether the session defers its tool schemas behind `ToolSearch`; True
                adds `ToolSearch` to `tools` and sets `ENABLE_TOOL_SEARCH=true` in the env.
            plugins: The plugin roots the session loads; with any, the session holds the
                `Skill` tool, allowed in both permission modes.
            mcp_servers: The external MCP server entries served beside `jarvis`, by name.
            rewind: The session id and the message uuid the session resumes up to, under a new
                session id (`resume`, `resume_session_at`, `fork_session=True`).
            resume: The id of a persisted session the client continues under that id.
            session_id: The UUID the session (a rewind's fork included) takes as its own id.
            fenced_tools: The tool names a `PreToolUse` hook denies.
            gate: The verdict each tool call waits for; None opens the session without the
                commit gate.

        Returns:
            The client options.

        Raises:
            ValueError: `system_prompt` or `cwd` is a relative path.
        """
        for name, path in (("system_prompt", system_prompt), ("cwd", cwd)):
            if not path.is_absolute():
                raise ValueError(f"{name} {path} is a relative path")
        auto = role == AGENT_ROLE or (self._config.permissions == "auto" and role == MIND_ROLE)
        session_model = model or self._config.roles[role]
        env = {
            "CLAUDE_CODE_ENTRYPOINT": ENTRYPOINT,
            "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
            "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        }
        if role not in PERSISTENT_ROLES:
            env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
        if role in LIVE_ROLES:
            timeout_ms = str(round(self._config.request_timeout_s * 1000))
            env["API_TIMEOUT_MS"] = timeout_ms
            env["CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS"] = timeout_ms
            env["CLAUDE_CODE_MAX_RETRIES"] = str(self._config.request_retries)
        tool_ms = str(round(self._config.tool_timeout_s * 1000))
        env["BASH_DEFAULT_TIMEOUT_MS"] = tool_ms
        env["BASH_MAX_TIMEOUT_MS"] = tool_ms
        env["MCP_TOOL_TIMEOUT"] = tool_ms
        if self._config.config_dir is not None:
            env["CLAUDE_CONFIG_DIR"] = str(self._config.config_dir)
        if not auto_compact:
            env["DISABLE_AUTO_COMPACT"] = "1"
        if tool_search:
            env["ENABLE_TOOL_SEARCH"] = "true"
            tools = [*tools, "ToolSearch"]
        if plugins:
            tools = [*tools, "Skill"]
        writing = auto and writes
        closed = [name for name in DISALLOWED_TOOLS if role != AGENT_ROLE or name != "Bash"]
        session_tools = [
            *tools,
            *(name for name in DISALLOWED_TOOLS if writing and name not in tools),
        ]
        mcp_names = [
            f"mcp__jarvis__{name}"
            for name in mcp_tools
            if not auto or name not in judged_tools
        ]
        allowed_tools = (
            [
                name
                for name in session_tools
                if name in ("Read", "Glob", "Grep", "ToolSearch", "Skill")
            ]
            + mcp_names
            if auto
            else [*session_tools, *mcp_names]
        )
        if chrome is not None and not auto:
            allowed_tools.append(CHROME_TOOLS)
        external = dict(mcp_servers or {})
        if not auto:
            allowed_tools += [f"mcp__{name}" for name in external]
        disallowed_tools = [
            *([] if writing else closed),
            *(LONG_WORK_TOOLS if role in WORKING_ROLES else []),
        ]
        hooks: dict[Any, list[HookMatcher]] = {}
        if read_roots is not None:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(
                    matcher="Read|Glob|Grep|Write|Edit|NotebookEdit",
                    hooks=[FolderPolicyHook(read_roots, list(write_roots), list(deny))],
                    on_failure="block",
                )
            )
        if fenced_tools:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(
                    matcher=f"mcp__.*__({'|'.join(sorted(fenced_tools))})",
                    hooks=[ToolFence(frozenset(fenced_tools))],
                    on_failure="block",
                )
            )
        if chrome is not None:
            held = None if gate is None else CommitGateHook(gate)
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(
                    matcher="mcp__claude-in-chrome__.*",
                    hooks=[ChromeHook(chrome, held)],
                    on_failure="block",
                )
            )
        if gate is not None:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(
                    hooks=[CommitGateHook(gate)],
                    timeout=COMMIT_WAIT_S,
                    on_failure="block",
                )
            )
        if prompt_context is not None:

            async def submit_context(input_data: Any, tool_use_id: str | None, context: Any):
                return {
                    "hookSpecificOutput": {
                        "hookEventName": "UserPromptSubmit",
                        "additionalContext": await prompt_context(),
                    }
                }

            hooks["UserPromptSubmit"] = [HookMatcher(hooks=[submit_context])]
        extra_args: dict[str, str | None] = (
            {} if role in PERSISTENT_ROLES else {"no-session-persistence": None}
        )
        if session_id is not None:
            extra_args["session-id"] = session_id
        if replay:
            extra_args["replay-user-messages"] = None
        if chrome is not None:
            extra_args["chrome"] = None
        options = ClaudeAgentOptions(
            model=session_model,
            effort=effort,
            system_prompt={"type": "file", "path": str(system_prompt)},
            cwd=cwd,
            tools=DEFAULT_TOOLS if auto and role != AGENT_ROLE else session_tools,
            allowed_tools=allowed_tools,
            disallowed_tools=disallowed_tools,
            mcp_servers={**({"jarvis": mcp} if mcp is not None else {}), **external},
            strict_mcp_config=True,
            permission_mode="auto" if auto else "dontAsk",
            setting_sources=[],
            env=env,
            settings=str(settings) if settings else None,
            add_dirs=[*write_roots, *add_dirs],
            extra_args=extra_args,
            hooks=hooks or None,
            max_budget_usd=max_budget_usd,
            include_partial_messages=partial,
            forward_subagent_text=True,
            thinking=None if thinking is None else {"type": thinking},
            max_buffer_size=MAX_BUFFER_SIZE,
            plugins=[{"type": "local", "path": str(root)} for root in plugins],
            resume=resume if rewind is None else rewind[0],
            resume_session_at=None if rewind is None else rewind[1],
            fork_session=rewind is not None,
        )
        logger.debug(
            "Client options: role={} model={} effort={} permission_mode={} cwd={!r} tools={!r}",
            role,
            options.model,
            effort,
            options.permission_mode,
            str(cwd),
            options.tools,
        )
        return options
