from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, McpSdkServerConfig

from jarvis.config.claude_config import ClaudeConfig
from jarvis.contracts.literals import Effort, Role
from jarvis.sdk.chrome_hook import ChromeHook
from jarvis.sdk.folder_policy_hook import FolderPolicyHook
from jarvis.sdk.repeat_breaker_hook import RepeatBreakerHook

DISALLOWED_TOOLS = ["Write", "Edit", "Bash", "NotebookEdit"]
MAX_BUFFER_SIZE = 16 * 1024 * 1024
MIND_ROLE: Role = "responder"
REFLECT_ROLE: Role = "reflect"
WORKER_ROLE: Role = "worker"
LIVE_ROLES: tuple[Role, ...] = (MIND_ROLE,)
CHROME_TOOLS = "mcp__claude-in-chrome"
ENTRYPOINT = "sdk-py-jarvis"


class ClientFactory:
    """Builds the `ClaudeAgentOptions` of every Jarvis client.

    Every option set carries `strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS="false"` in
    the env, a file-form system prompt, the model alias of the role from `ClaudeConfig.roles` or
    the `model` given, a 16 MiB `max_buffer_size`, and the flag `--no-session-persistence`.
    `persist=True` leaves the session on disk under its `session_id`; `resume` reopens the session
    stored under that id. A session without `persist` also carries
    `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`; a persisted session writes its transcript, which `resume`
    reads.

    With `ClaudeConfig.permissions == "auto"`, the `worker` role opens at `permission_mode="auto"`.
    A writing worker (`writes=True`) adds the four mutating built-ins to `tools` and clears
    `disallowed_tools`; a read-only auto worker keeps `tools` as given and the four mutating
    built-ins in `disallowed_tools`. In auto mode `allowed_tools` holds the `Read`, `Glob`,
    `Grep` and `Agent` entries of `tools` plus the MCP names, so `WebSearch` and `WebFetch`
    reach the permission classifier on every call. Every other session opens at
    `permission_mode="dontAsk"`, allows all of `tools` and the MCP names, and lists the four
    mutating built-ins in `disallowed_tools`.

    `trusted=True` on an auto worker loads the project settings and CLAUDE.md files of its folder:
    `setting_sources` is `["project"]` and the env leaves `CLAUDE_CODE_DISABLE_CLAUDE_MDS` unset.
    Every other session opens with `setting_sources=[]` and the env sets
    `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`.

    Every session opened with `read_roots` carries the folder-policy hook, which bounds reads,
    writes and credential paths for the file tools. `settings` names the settings file that holds
    the session's deny rules; `add_dirs` carries `write_roots` to the CLI.

    The `env` of the live role (`LIVE_ROLES`: the mind, the speaking path) carries
    `API_TIMEOUT_MS` and `CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS` set to
    `ClaudeConfig.request_timeout_s` in milliseconds and `CLAUDE_CODE_MAX_RETRIES` set to
    `ClaudeConfig.request_retries`; the CLI ends a request to an unreachable API with an error
    result once the timeouts elapse. Every other role, the reflective self and the workers
    included, runs with the CLI's defaults for these three variables.

    Every session forwards its sub-agents' text as messages and sets
    `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, so a sub-agent launched through the `Agent` tool
    runs to its report inside the launching call.

    `max_turns`, given for the heartbeat's read sessions alone, caps the turns of each query.

    Thinking, when on, leaves `display` unset for every role.

    `chrome` starts the session with the Claude in Chrome integration (`extra_args["chrome"]`)
    and, in `safe` mode, allows the server rule `mcp__claude-in-chrome`; in `auto` mode the
    permission classifier judges each browser call and the rule stays out of `allowed_tools`.
    Chrome opens through `ChromeHook` on the first browser call.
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
        prompt_context: Callable[[], Awaitable[str]] | None = None,
        read_roots: list[Path] | None = None,
        write_roots: Sequence[Path] = (),
        deny: Sequence[str] = (),
        settings: Path | None = None,
        writes: bool = False,
        trusted: bool = False,
        chrome: Callable[[], Awaitable[bool]] | None = None,
        session_id: str | None = None,
        resume: str | None = None,
        persist: bool = False,
        replay: bool = False,
        worker_mcp: McpSdkServerConfig | None = None,
        loop_guard: bool = False,
        max_budget_usd: float | None = None,
        max_turns: int | None = None,
        partial: bool = False,
        thinking: Literal["adaptive", "disabled"] | None = None,
        auto_compact: bool = True,
        tool_search: bool = False,
        plugins: Sequence[Path] = (),
    ) -> ClaudeAgentOptions:
        """Returns the options of one client.

        Args:
            role: The role, which selects the model alias.
            effort: The effort level, fixed for the client's lifetime.
            model: The model alias of this client; None uses the role's alias from
                `ClaudeConfig.roles`.
            system_prompt: The absolute path of the file holding the system prompt.
            cwd: The absolute working directory of the CLI process.
            tools: The built-in tools placed in context and allowed.
            mcp: The in-process MCP server registered as `jarvis`.
            mcp_tools: The tool names of `mcp`, allowed as `mcp__jarvis__<name>`.
            prompt_context: Returns the `additionalContext` of each `UserPromptSubmit`.
            read_roots: The roots the file tools read from; `None` opens the session without the
                folder-policy hook.
            write_roots: The folders the file tools write to, passed to `add_dirs`.
            deny: The credential patterns the folder-policy hook denies.
            settings: The settings file that holds the session's deny rules.
            writes: Whether the auto worker holds the mutating built-ins.
            trusted: Whether the auto worker loads its folder's project settings and CLAUDE.md
                files.
            chrome: The readiness check that opens Chrome on the first browser call; None opens
                the session without the browser.
            session_id: The id of the session on disk.
            resume: The id of the session to reopen.
            persist: Whether the session stays on disk after it closes.
            replay: Whether the CLI echoes each query when it takes it up.
            worker_mcp: The in-process MCP server of the worker tools; it takes the place of
                `mcp`, and `mcp_tools` names its tools.
            loop_guard: Whether the third identical tool call is denied.
            max_budget_usd: The USD cap of the client.
            max_turns: The most turns of one query; None keeps the CLI default.
            partial: Whether text streams as `StreamEvent` deltas.
            thinking: The thinking mode; `None` uses the CLI default.
            auto_compact: Whether the CLI compacts the conversation near its window; False sets
                `DISABLE_AUTO_COMPACT=1` in the env.
            tool_search: Whether the session defers its tool schemas behind `ToolSearch`; True
                adds `ToolSearch` to `tools` and sets `ENABLE_TOOL_SEARCH=true` in the env.
            plugins: The plugin roots the session loads; with any, the session holds the
                `Skill` tool, allowed in both permission modes. A worker-role option.

        Returns:
            The client options.

        Raises:
            ValueError: `system_prompt` or `cwd` is a relative path.
        """
        for name, path in (("system_prompt", system_prompt), ("cwd", cwd)):
            if not path.is_absolute():
                raise ValueError(f"{name} {path} is a relative path")
        if worker_mcp is not None:
            mcp = worker_mcp
        auto = self._config.permissions == "auto" and role == WORKER_ROLE
        env = {
            "CLAUDE_CODE_ENTRYPOINT": ENTRYPOINT,
            "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
            "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        }
        if not persist:
            env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
        if role in LIVE_ROLES:
            timeout_ms = str(round(self._config.request_timeout_s * 1000))
            env["API_TIMEOUT_MS"] = timeout_ms
            env["CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS"] = timeout_ms
            env["CLAUDE_CODE_MAX_RETRIES"] = str(self._config.request_retries)
        if not (auto and trusted):
            env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
        if self._config.config_dir is not None:
            env["CLAUDE_CONFIG_DIR"] = str(self._config.config_dir)
        if not auto_compact:
            env["DISABLE_AUTO_COMPACT"] = "1"
        if tool_search:
            env["ENABLE_TOOL_SEARCH"] = "true"
            tools = [*tools, "ToolSearch"]
        if plugins:
            tools = [*tools, "Skill"]
        session_tools = [*tools, *(DISALLOWED_TOOLS if writes else [])] if auto else list(tools)
        mcp_names = [f"mcp__jarvis__{name}" for name in mcp_tools]
        allowed_tools = (
            [
                name
                for name in session_tools
                if name in ("Read", "Glob", "Grep", "Agent", "ToolSearch", "Skill")
            ]
            + mcp_names
            if auto
            else [*session_tools, *mcp_names]
        )
        if chrome is not None and not auto:
            allowed_tools.append(CHROME_TOOLS)
        hooks: dict[Any, list[HookMatcher]] = {}
        if read_roots is not None:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(
                    matcher="Read|Glob|Grep|Write|Edit|NotebookEdit",
                    hooks=[FolderPolicyHook(read_roots, list(write_roots), list(deny))],
                    on_failure="block",
                )
            )
        if loop_guard:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(hooks=[RepeatBreakerHook()], on_failure="block")
            )
        if chrome is not None:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(
                    matcher="mcp__claude-in-chrome__.*",
                    hooks=[ChromeHook(chrome)],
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
        extra_args: dict[str, None] = {}
        if not persist:
            extra_args["no-session-persistence"] = None
        if replay:
            extra_args["replay-user-messages"] = None
        if chrome is not None:
            extra_args["chrome"] = None
        return ClaudeAgentOptions(
            model=model or self._config.roles[role],
            effort=effort,
            system_prompt={"type": "file", "path": str(system_prompt)},
            cwd=cwd,
            tools=session_tools,
            allowed_tools=allowed_tools,
            disallowed_tools=[] if auto and writes else list(DISALLOWED_TOOLS),
            mcp_servers={"jarvis": mcp} if mcp is not None else {},
            strict_mcp_config=True,
            permission_mode="auto" if auto else "dontAsk",
            setting_sources=["project"] if auto and trusted else [],
            env=env,
            settings=str(settings) if settings else None,
            add_dirs=list(write_roots),
            session_id=session_id,
            resume=resume,
            extra_args=extra_args,
            hooks=hooks or None,
            max_budget_usd=max_budget_usd,
            max_turns=max_turns,
            include_partial_messages=partial,
            forward_subagent_text=True,
            thinking=None if thinking is None else {"type": thinking},
            max_buffer_size=MAX_BUFFER_SIZE,
            plugins=[{"type": "local", "path": str(root)} for root in plugins],
        )
