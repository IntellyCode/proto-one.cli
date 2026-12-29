import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, HookMatcher
from claude_agent_sdk.types import ToolsPreset
from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.config.claude_config import ClaudeConfig
from jarvis.config.usage_config import UsageConfig
from jarvis.contracts.literals import Effort, Role, Thinking
from jarvis.memory.kv_store import KvStore
from jarvis.personality.owner_name import OwnerName
from jarvis.sdk.chrome_hook import ChromeHook
from jarvis.sdk.client_factory import LONG_WORK_TOOLS, ClientFactory
from jarvis.sdk.commit_gate_hook import CommitGateHook
from jarvis.sdk.read_tools import READ_TOOLS
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.run_sink import RunSink
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.tool_fence import ToolFence
from jarvis.sdk.usage_gate import UsageGate
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.tools import Access, Act, Toolset

PROBE_PROMPT = "Reply with the single word: ready."
MUTATING_TOOLS = ["Write", "Edit", "Bash", "NotebookEdit"]
DEFAULT_TOOLS: ToolsPreset = {"type": "preset", "preset": "claude_code"}
AGENT_TOOLS = ["Read", "Glob", "Grep", "WebSearch", "WebFetch"]
PREAPPROVED = ("Read", "Glob", "Grep", "ToolSearch", "Skill")
"""The built-in tools an `auto` mode session runs without the permission classifier."""
APPROVED_ACTS = {Act.LOOK, Act.CHANGE}
COMMIT_WAIT_S = 600.0
PROBE_TIMEOUT_S = 120.0
"""The longest one usage probe runs, in seconds."""


class ClaudeGateway:
    """The single entry point to Claude: opens the metered sessions of its three kinds.

    `open_mind()` opens System 1's session, `open_agent()` an agent's and `ask_once()` asks one
    question in a fresh session, with no tools or, given a toolset, with read tools and those. A
    session of the latter kind is the same in both permission modes. `claude.permissions` decides
    what each other session holds, here and nowhere else: under `safe` no session holds a shell, a
    file write or a tool above `LOOK`, and the Chrome integration and the external MCP servers,
    whose tools state no act, stay closed; under `auto` System 1 and the agents hold the mutating
    built-ins and every tool of their `toolset`, with `LOOK` and `CHANGE` tools allowed and
    `JUDGED` and `SEND` tools judged by the permission classifier. `LONG_WORK_TOOLS` are closed to
    every session with tools in every mode.

    The gateway composes its `UsageGate` from the usage settings and a store. Every opening raises
    `UsagePausedError` with the gate's refusal line while usage is spent; `probe()` asks past the
    gate whether usage returned. A limit that a session of the `interpretation` role meets stays
    with that session, since it may be Opus's own while the other roles' models answer. `access`
    holds the path rules of the sessions with file tools.
    """

    def __init__(
        self,
        claude: ClaudeConfig,
        sink: RunSink,
        bus: EventBus,
        usage: UsageConfig | None = None,
        store: KvStore | None = None,
        owner: OwnerName | None = None,
        probe_prompt: Path | None = None,
        probe_cwd: Path | None = None,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        access: Access | None = None,
    ):
        self._claude = claude
        self._access = access
        self._factory = ClientFactory(claude, access)
        self._sink = sink
        self._bus = bus
        self._usage = usage
        self._gate = (
            None if usage is None or store is None else UsageGate(usage, store, owner, now, sleep)
        )
        self._probe_prompt = probe_prompt
        self._probe_cwd = probe_cwd

    @property
    def usage(self) -> UsageGate | None:
        """Returns the usage gate, or None when the gateway runs without one."""
        return self._gate

    @property
    def available(self) -> bool:
        """Returns whether Claude usage is available."""
        return self._gate is None or self._gate.available

    @property
    def refusal(self) -> str:
        """Returns the gate's refusal line, empty when the gateway runs without a usage gate."""
        return "" if self._gate is None else self._gate.refusal()

    async def open_mind(
        self,
        job_id: str,
        *,
        effort: Effort,
        system_prompt: Path,
        cwd: Path,
        toolset: Toolset,
        read_files: bool,
        add_dirs: Sequence[Path],
        settings: Path,
        session_id: str,
        prompt_context: Callable[[], Awaitable[str]],
        gate: Callable[[str | None], Awaitable[bool]],
        thinking: Thinking | None,
        tool_search: bool,
        plugins: Sequence[Path],
        mcp_servers: Mapping[str, dict[str, Any]],
        chrome: Callable[[], Awaitable[bool]] | None,
        rewind: tuple[str, str] | None,
    ) -> SdkSession:
        """Connects System 1's session and returns it.

        The session is the `responder` role's model with partial messages, echoes of its queries
        and no auto-compaction, keeps its transcript, and ends a request to an unreachable API
        after `claude.request_timeout_s` and `claude.request_retries`. Under `auto` it opens in
        auto permission mode with Claude Code's default tools; under `safe` it holds the read
        tools alone.

        Args:
            job_id: The job the session's runs are metered under.
            effort: The effort level.
            system_prompt: The absolute path of the system prompt file.
            cwd: The absolute working directory.
            toolset: The tools of the `jarvis` server.
            read_files: Whether the session holds `Read`, `Glob` and `Grep`.
            add_dirs: Further folders the CLI process reads beside `cwd`.
            settings: The file that receives the deny rules of the file tools.
            session_id: The UUID the session (a rewind's fork included) takes as its own id.
            prompt_context: Returns the `additionalContext` of each `UserPromptSubmit`.
            gate: The verdict each tool call other than `speak` and `ToolSearch` waits for by its
                tool-use id, up to
                `COMMIT_WAIT_S` seconds; False denies the call.
            thinking: The thinking mode; None uses the CLI default.
            tool_search: Whether the tool schemas load on demand through `ToolSearch`.
            plugins: The plugin roots, which bring the `Skill` tool.
            mcp_servers: The external MCP server entries served beside `jarvis`, under `auto`.
            chrome: The readiness check that opens Chrome on the first browser call, under
                `auto`; None opens the session without the browser.
            rewind: The session id and message uuid to resume up to, under a new session id.

        Raises:
            UsagePausedError: When usage is spent.
        """
        self._admit()
        acting = self._claude.permissions == "auto"
        tools = list(READ_TOOLS) if read_files else []
        builtins, env = _optional_tools(tools, tool_search, plugins, writing=acting)
        approved = [n for n in builtins if not acting or n in PREAPPROVED]
        chrome = chrome if acting else None
        timeout_ms = str(round(self._claude.request_timeout_s * 1000))
        env |= {
            "API_TIMEOUT_MS": timeout_ms,
            "CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS": timeout_ms,
            "CLAUDE_CODE_MAX_RETRIES": str(self._claude.request_retries),
            "DISABLE_AUTO_COMPACT": "1",
        }

        async def submit_context(input_data: Any, tool_use_id: str | None, context: Any):
            return {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": await prompt_context(),
                }
            }

        calls = []
        if chrome is not None:
            calls.append(
                HookMatcher(
                    matcher="mcp__claude-in-chrome__.*",
                    hooks=[ChromeHook(chrome, CommitGateHook(gate))],
                    on_failure="block",
                )
            )
        calls.append(
            HookMatcher(hooks=[CommitGateHook(gate)], timeout=COMMIT_WAIT_S, on_failure="block")
        )
        flags: dict[str, str | None] = {"session-id": session_id, "replay-user-messages": None}
        if chrome is not None:
            flags["chrome"] = None
        options = self._factory.options(
            model=self._claude.roles["responder"],
            effort=effort,
            system_prompt=system_prompt,
            cwd=cwd,
            settings=settings,
            env=env,
            hooks={
                "PreToolUse": calls,
                "UserPromptSubmit": [HookMatcher(hooks=[submit_context])],
            },
            extra_args=flags,
            tools=DEFAULT_TOOLS if acting else builtins,
            allowed_tools=[*approved, *_allowed(toolset, acting)],
            disallowed_tools=[*([] if acting else MUTATING_TOOLS), *LONG_WORK_TOOLS],
            mcp_servers={
                "jarvis": toolset.server("jarvis", *_served(acting)),
                **(mcp_servers if acting else {}),
            },
            permission_mode="auto" if acting else "dontAsk",
            add_dirs=list(add_dirs),
            plugins=_local(plugins),
            include_partial_messages=True,
            thinking=None if thinking is None else {"type": thinking},
            resume=None if rewind is None else rewind[0],
            resume_session_at=None if rewind is None else rewind[1],
            fork_session=rewind is not None,
        )
        return await self._connect("responder", job_id, options, toolset)

    async def open_agent(
        self,
        job_id: str,
        *,
        model: str,
        effort: Effort,
        system_prompt: Path,
        cwd: Path,
        toolset: Toolset,
        add_dirs: Sequence[Path],
        settings: Path,
        tool_search: bool,
        plugins: Sequence[Path],
        fenced_tools: Sequence[str],
        resume: str | None,
    ) -> SdkSession:
        """Connects an agent's session and returns it.

        The session opens in auto permission mode in every mode, with `AGENT_TOOLS` (and the
        mutating built-ins under `auto`), echoes its queries and keeps its transcript.

        Args:
            job_id: The job the session's runs are metered under.
            model: The model alias.
            effort: The effort level.
            system_prompt: The absolute path of the system prompt file.
            cwd: The absolute working directory.
            toolset: The tools of the `jarvis` server.
            add_dirs: Further folders the CLI process reads beside `cwd`.
            settings: The file that receives the deny rules of the file tools.
            tool_search: Whether the tool schemas load on demand through `ToolSearch`.
            plugins: The plugin roots, which bring the `Skill` tool.
            fenced_tools: The tool names a `PreToolUse` hook denies under every MCP server.
            resume: The id of a persisted session to continue under that id.

        Raises:
            UsagePausedError: When usage is spent.
        """
        self._admit()
        acting = self._claude.permissions == "auto"
        builtins, env = _optional_tools(list(AGENT_TOOLS), tool_search, plugins, writing=acting)
        hooks = {}
        if fenced_tools:
            fence = HookMatcher(
                matcher=f"mcp__.*__({'|'.join(sorted(fenced_tools))})",
                hooks=[ToolFence(frozenset(fenced_tools))],
                on_failure="block",
            )
            hooks["PreToolUse"] = [fence]
        options = self._factory.options(
            model=model,
            effort=effort,
            system_prompt=system_prompt,
            cwd=cwd,
            settings=settings,
            env=env,
            hooks=hooks,
            extra_args={"replay-user-messages": None},
            tools=builtins,
            allowed_tools=[
                *(n for n in builtins if n in PREAPPROVED),
                *_allowed(toolset, acting),
            ],
            disallowed_tools=[*([] if acting else MUTATING_TOOLS), *LONG_WORK_TOOLS],
            mcp_servers={"jarvis": toolset.server("jarvis", *_served(acting))},
            permission_mode="auto",
            add_dirs=list(add_dirs),
            plugins=_local(plugins),
            resume=resume,
        )
        return await self._connect("agent", job_id, options, toolset)

    async def ask_once(
        self,
        role: Role,
        prompt: str,
        system_prompt: Path,
        cwd: Path,
        max_budget_usd: float,
        *,
        effort: Effort,
        job_id: str,
        toolset: Toolset | None = None,
        access: Access | None = None,
        settings_dir: Path | None = None,
        timeout_s: float | None = None,
    ) -> tuple[str, RunResult]:
        """Asks `role` one question in a fresh session and returns its text and result.

        The call creates `cwd`, opens a session with no transcript, asks `prompt` and closes the
        session on success, on an exception and on cancellation. The session holds no tools. With
        a `toolset` it holds `Read`, `Glob`, `Grep` and the toolset's `LOOK` tools, each approved,
        and no other tool.

        Args:
            role: The role, which selects the model alias.
            prompt: The question sent to the session.
            system_prompt: The absolute path of the system prompt file.
            cwd: The absolute working directory; created when absent.
            max_budget_usd: The USD cap of the session.
            effort: The effort level.
            job_id: The job the session's runs are metered under, and the name of its settings
                file.
            toolset: The tools of the `jarvis` server.
            access: The path rules of the file tools of a session with a `toolset`; None takes the
                gateway's.
            settings_dir: The folder that receives the session's settings file, required with a
                `toolset`.
            timeout_s: The seconds the question may take; None leaves it unbounded.

        Returns:
            The assistant text of the query and its `RunResult`.

        Raises:
            UsagePausedError: When usage is spent.
            TimeoutError: When the question runs past `timeout_s`.
        """
        self._admit()
        tools = {}
        if toolset is not None:
            access = access or self._access
            tools = {
                "access": access,
                "settings": settings_dir / f"{job_id}.settings.json",
                "tools": list(READ_TOOLS),
                "allowed_tools": [*READ_TOOLS, *_allowed(toolset, False)],
                "disallowed_tools": [*MUTATING_TOOLS, *LONG_WORK_TOOLS],
                "mcp_servers": {"jarvis": toolset.server("jarvis", *_served(False))},
                "add_dirs": list(access.read),
            }
        return await self._ask(
            role,
            prompt,
            system_prompt,
            cwd,
            max_budget_usd,
            effort,
            job_id,
            timeout_s=timeout_s,
            **tools,
        )

    async def probe(self) -> bool:
        """Asks one word of the probe role, past the usage gate; returns whether Claude answered."""
        if (
            self._gate is None
            or self._usage is None
            or self._probe_prompt is None
            or self._probe_cwd is None
        ):
            return False
        try:
            _, result = await self._ask(
                "probe",
                PROBE_PROMPT,
                self._probe_prompt,
                self._probe_cwd,
                self._usage.probe_budget_usd,
                "low",
                "usage-probe",
                timeout_s=PROBE_TIMEOUT_S,
            )
        except UsagePausedError:
            logger.debug("Usage probe met the limit")
            return False
        except Exception:
            logger.exception("Usage probe failed")
            return False
        answered = not result.is_error
        logger.debug("Usage probe answered: answered={}", answered)
        return answered

    async def _ask(
        self,
        role: Role,
        prompt: str,
        system_prompt: Path,
        cwd: Path,
        max_budget_usd: float,
        effort: Effort,
        job_id: str,
        timeout_s: float | None = None,
        **tools: Any,
    ) -> tuple[str, RunResult]:
        cwd.mkdir(parents=True, exist_ok=True)
        options = self._factory.options(
            model=self._claude.roles[role],
            effort=effort,
            system_prompt=system_prompt,
            cwd=cwd,
            persist=False,
            permission_mode="dontAsk",
            max_budget_usd=max_budget_usd,
            **{"tools": [], "disallowed_tools": list(MUTATING_TOOLS), **tools},
        )
        session = await self._connect(role, job_id, options)
        try:
            async with asyncio.timeout(timeout_s) as limit:
                return await session.text(prompt)
        except TimeoutError:
            if not limit.expired():
                raise
            raise TimeoutError(
                f"The {role} question got no answer within {timeout_s:g} s"
            ) from None
        finally:
            try:
                await session.close()
            except Exception:
                logger.exception("Closing a one-question session failed")

    def _admit(self):
        if not self.available:
            raise UsagePausedError(self.refusal)

    async def _connect(
        self, role: Role, job_id: str, options: ClaudeAgentOptions, toolset: Toolset | None = None
    ) -> SdkSession:
        logger.debug(
            "Session opens: role={} job={} model={} effort={} permission_mode={} cwd={!r} "
            "tools={!r} judged={!r}",
            role,
            job_id,
            options.model,
            options.effort,
            options.permission_mode,
            str(options.cwd),
            options.tools,
            []
            if toolset is None or self._claude.permissions != "auto"
            else toolset.names(Act.JUDGED, Act.SEND),
        )
        client = ClaudeSDKClient(options)
        await client.connect()
        gate = None if role == "interpretation" else self._gate
        return SdkSession(client, role, job_id, self._sink, self._bus, gate=gate)


def _optional_tools(
    tools: list[str], tool_search: bool, plugins: Sequence[Path], *, writing: bool
) -> tuple[list[str], dict[str, str]]:
    """Returns a session's built-in tools and the env they need.

    `tool_search` adds `ToolSearch`, `plugins` add `Skill`, and the mutating built-ins are there
    with `writing` alone.
    """
    env = {}
    if tool_search:
        env["ENABLE_TOOL_SEARCH"] = "true"
        tools = [*tools, "ToolSearch"]
    if plugins:
        tools = [*tools, "Skill"]
    if not writing:
        return [name for name in tools if name not in MUTATING_TOOLS], env
    return [*tools, *(name for name in MUTATING_TOOLS if name not in tools)], env


def _local(plugins: Sequence[Path]) -> list[dict[str, str]]:
    """Returns the SDK entries of the plugin roots."""
    return [{"type": "local", "path": str(root)} for root in plugins]


def _served(acting: bool) -> tuple[Act, ...]:
    """Returns the acts of the tools a session's `jarvis` server holds."""
    return tuple(Act) if acting else (Act.LOOK,)


def _allowed(toolset: Toolset, acting: bool) -> list[str]:
    """Returns the `jarvis` tools a session runs without the permission classifier."""
    approved = APPROVED_ACTS & set(_served(acting))
    return [f"mcp__jarvis__{name}" for name in toolset.names(*approved)]
