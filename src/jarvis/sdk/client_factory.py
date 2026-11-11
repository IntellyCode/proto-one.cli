from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, McpSdkServerConfig

from jarvis.config.claude_config import ClaudeConfig
from jarvis.contracts.literals import Effort, Role
from jarvis.sdk.tool_budget_hook import ToolBudgetHook
from jarvis.sdk.wiki_confinement_hook import WikiConfinementHook

DISALLOWED_TOOLS = ["Write", "Edit", "Bash", "NotebookEdit"]
MAX_BUFFER_SIZE = 16 * 1024 * 1024
MIND_ROLE: Role = "responder"
WORKER_ROLE: Role = "worker"
LIVE_ROLES: tuple[Role, ...] = (MIND_ROLE, "voice")


class ClientFactory:
    """Builds the `ClaudeAgentOptions` of every Jarvis client.

    Every option set carries `setting_sources=[]`, `permission_mode="dontAsk"`, the four mutating
    built-ins in `disallowed_tools`, a file-form system prompt, the model alias of the role from
    `ClaudeConfig.roles`, an `env` that disables CLAUDE.md files and attachments, and a 16 MiB
    `max_buffer_size`, the largest JSON message the SDK reads from the CLI's stdout.
    `strict_mcp_config=True` and `ENABLE_CLAUDEAI_MCP_SERVERS="false"` restrict each session's MCP
    servers to the in-process `jarvis` server given as `mcp`. The mind role, `responder`, thinks
    with display `summarized` whenever its thinking is on, so its thinking streams as text.

    With `ClaudeConfig.permissions == "auto"`, the `worker` role opens with
    `setting_sources=["project"]`, `permission_mode="auto"`, an empty `disallowed_tools` and the
    four mutating built-ins added to `tools`, and an `env` without `CLAUDE_CODE_DISABLE_CLAUDE_MDS`
    so the project's CLAUDE.md files load; every other role keeps the options above.

    The `env` of the live roles (`LIVE_ROLES`: the mind and the voice) carries `API_TIMEOUT_MS`
    and `CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS` set to `ClaudeConfig.request_timeout_s` in
    milliseconds and `CLAUDE_CODE_MAX_RETRIES` set to `ClaudeConfig.request_retries`; the CLI
    ends a request to an unreachable API with an error result once the timeouts elapse. Every
    other role runs with the CLI's defaults for these three variables.

    Every session holds its transcript and prompt history in the memory of its CLI process only:
    the CLI runs with `--no-session-persistence`, the flag the TypeScript SDK sends for
    `persistSession: false`, and with `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`.
    """

    def __init__(self, config: ClaudeConfig):
        self._config = config

    def options(
        self,
        role: Role,
        effort: Effort,
        *,
        system_prompt: Path,
        cwd: Path,
        max_turns: int,
        tools: Sequence[str] = (),
        mcp: McpSdkServerConfig | None = None,
        mcp_tools: Sequence[str] = (),
        prompt_context: Callable[[], Awaitable[str]] | None = None,
        confine: list[Path] | None = None,
        tool_cap: int | None = None,
        max_budget_usd: float | None = None,
        partial: bool = False,
        thinking: Literal["adaptive", "disabled"] | None = None,
        auto_compact: bool = True,
    ) -> ClaudeAgentOptions:
        """Returns the options of one client.

        Args:
            role: The role, which selects the model alias.
            effort: The effort level, fixed for the client's lifetime.
            system_prompt: The absolute path of the file holding the system prompt.
            cwd: The absolute working directory of the CLI process.
            max_turns: The turn cap of one query.
            tools: The built-in tools placed in context and allowed.
            mcp: The in-process MCP server registered as `jarvis`.
            mcp_tools: The tool names of `mcp`, allowed as `mcp__jarvis__<name>`.
            prompt_context: Returns the `additionalContext` of each `UserPromptSubmit`.
            confine: The roots `Read`, `Glob` and `Grep` are confined to.
            tool_cap: The tool-call budget of the client.
            max_budget_usd: The USD cap of the client.
            partial: Whether text streams as `StreamEvent` deltas.
            thinking: The thinking mode; `None` uses the CLI default.
            auto_compact: Whether the CLI compacts the conversation near its window; False sets
                `DISABLE_AUTO_COMPACT=1` in the env.

        Returns:
            The client options.

        Raises:
            ValueError: `system_prompt` or `cwd` is a relative path.
        """
        for name, path in (("system_prompt", system_prompt), ("cwd", cwd)):
            if not path.is_absolute():
                raise ValueError(f"{name} {path} is a relative path")
        auto = self._config.permissions == "auto" and role == WORKER_ROLE
        env = {
            "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
            "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        }
        if role in LIVE_ROLES:
            timeout_ms = str(round(self._config.request_timeout_s * 1000))
            env["API_TIMEOUT_MS"] = timeout_ms
            env["CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS"] = timeout_ms
            env["CLAUDE_CODE_MAX_RETRIES"] = str(self._config.request_retries)
        if not auto:
            env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
        if self._config.config_dir is not None:
            env["CLAUDE_CONFIG_DIR"] = str(self._config.config_dir)
        if not auto_compact:
            env["DISABLE_AUTO_COMPACT"] = "1"
        hooks: dict[Any, list[HookMatcher]] = {}
        if confine is not None:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(
                    matcher="Read|Glob|Grep",
                    hooks=[WikiConfinementHook(confine)],
                    on_failure="block",
                )
            )
        if tool_cap is not None:
            hooks.setdefault("PreToolUse", []).append(
                HookMatcher(hooks=[ToolBudgetHook(tool_cap)], on_failure="block")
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
        thinking_config: dict[str, Any] | None = None
        if thinking is not None:
            thinking_config = {"type": thinking}
            if role == MIND_ROLE and thinking == "adaptive":
                thinking_config["display"] = "summarized"
        return ClaudeAgentOptions(
            model=self._config.roles[role],
            effort=effort,
            system_prompt={"type": "file", "path": str(system_prompt)},
            cwd=cwd,
            tools=[*tools, *DISALLOWED_TOOLS] if auto else list(tools),
            allowed_tools=[*tools, *(f"mcp__jarvis__{name}" for name in mcp_tools)],
            disallowed_tools=[] if auto else list(DISALLOWED_TOOLS),
            mcp_servers={"jarvis": mcp} if mcp is not None else {},
            strict_mcp_config=True,
            permission_mode="auto" if auto else "dontAsk",
            setting_sources=["project"] if auto else [],
            env=env,
            extra_args={"no-session-persistence": None},
            hooks=hooks or None,
            max_turns=max_turns,
            max_budget_usd=max_budget_usd,
            include_partial_messages=partial,
            thinking=thinking_config,
            max_buffer_size=MAX_BUFFER_SIZE,
        )
