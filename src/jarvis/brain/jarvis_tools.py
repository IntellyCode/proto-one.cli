import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from claude_agent_sdk import McpSdkServerConfig, SdkMcpTool, create_sdk_mcp_server, tool
from loguru import logger
from mcp.types import Tool

from jarvis.contracts import ListeningPort
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text

ALWAYS_LOADED = "anthropic/alwaysLoad"
"""The `_meta` key that loads a tool's schema with every session instead of behind ToolSearch."""


class JarvisTools:
    """The in-process MCP server `jarvis` with System 1's tools.

    `mute`, present with a listening port, closes the listening gate after a false wake or at a
    request to stop listening. `extra` tools are served beside it: the Mac, screen,
    transcription, reload and Claude Code session tools and the send gate. Every call logs one
    DEBUG line, `Tool returned: name= outcome= took_s=`, where the outcome is `ok`, `failed` or
    `stopped`. A handler that raises is logged with its traceback at ERROR and answers `The tool
    failed: <error>` with `is_error`, which marks the call failed;
    `on_action` hears successful calls only, as `on_action(name, args, result)` with the text of
    the result. Every call runs at once and is cancelled after `tool_timeout_s` seconds, which
    answers `The tool stopped after <n> s` with `is_error`. `judged` names the tools the permission
    classifier judges under `claude.permissions: auto`; `judged` lists those of them served.
    `always_loaded` names the tools whose schemas `server()` marks with `ALWAYS_LOADED`; a name
    served by no tool in the run is logged at DEBUG and skipped.
    """

    def __init__(
        self,
        on_action: Callable[[str, dict[str, Any], str], None],
        tool_timeout_s: float,
        listening: ListeningPort | None = None,
        extra: Sequence[SdkMcpTool[Any]] = (),
        judged: frozenset[str] = frozenset(),
        always_loaded: frozenset[str] = frozenset(),
    ):
        self._on_action = on_action
        self._tool_timeout_s = tool_timeout_s
        self._judged = judged
        self._listening = listening
        self.tools: list[SdkMcpTool[Any]] = []
        if listening is not None:
            self.tools.append(
                tool(
                    "mute",
                    "Stops you listening at the end of this reply.",
                    EMPTY_SCHEMA,
                )(self._mute)
            )
        self.tools += list(extra)
        for definition in self.tools:
            definition.handler = self._run(definition.name, definition.handler)
        for name in sorted(always_loaded - set(self.names)):
            logger.debug("Always-loaded tool {} is served by no tool in this run", name)
        self._always_loaded = always_loaded & set(self.names)

    def _run(
        self, name: str, handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
    ) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
        """Returns `handler` reported through `on_action`."""

        async def run(args: dict[str, Any]) -> dict[str, Any]:
            started_ts = time.monotonic()
            try:
                async with asyncio.timeout(self._tool_timeout_s) as limit:
                    result = await handler(args)
            except TimeoutError as exc:
                if limit.expired():
                    message = f"The tool stopped after {self._tool_timeout_s:g} s"
                else:
                    message = f"The tool stopped: {exc}"
                logger.warning("Tool {} stopped: {}", name, message)
                stopped = {**text(message), "is_error": True}
                _returned(name, "stopped", started_ts)
                return stopped
            except Exception as exc:
                logger.exception("Tool {} raised", name)
                failed = {**text(f"The tool failed: {exc}"), "is_error": True}
                _returned(name, "failed", started_ts)
                return failed
            reply = _result_text(result)
            _returned(name, "failed" if result.get("is_error") else "ok", started_ts)
            self._on_action(name, args, reply)
            return result

        return run

    @property
    def judged(self) -> list[str]:
        """Returns the served tool names the permission classifier judges, in server order."""
        return [name for name in self.names if name in self._judged]

    @property
    def names(self) -> list[str]:
        """Returns the tool names, in server order."""
        return [definition.name for definition in self.tools]

    def server(self) -> McpSdkServerConfig:
        """Returns a new in-process MCP server named `jarvis` carrying the tools.

        The always-loaded tools carry `ALWAYS_LOADED: True` in the `_meta` of their listed `Tool`.
        """
        config = create_sdk_mcp_server("jarvis", tools=self.tools)
        for wire in _listed_tools(config["instance"]):
            if wire.name in self._always_loaded:
                wire.meta = {**(wire.meta or {}), ALWAYS_LOADED: True}
        return config

    async def _mute(self, args: dict[str, Any]) -> dict[str, Any]:
        logger.debug("Mind mutes itself: reason=said_for_else")
        self._listening.request_mute("said_for_else")
        return text("Listening stops when this reply ends; the reply ends here.")


def _result_text(result: dict[str, Any]) -> str:
    return "\n".join(part["text"] for part in result["content"] if part["type"] == "text")


def _returned(name: str, outcome: str, started_ts: float):
    """Logs the end of the call `name` with its `outcome` and its time since `started_ts`."""
    logger.debug(
        "Tool returned: name={} outcome={} took_s={:.2f}",
        name,
        outcome,
        time.monotonic() - started_ts,
    )


def _listed_tools(server: Any) -> list[Tool]:
    """Returns the `Tool` objects the SDK built for `server` and serves from its `tools/list`.

    The SDK's handler answers from the list it built at creation and awaits nothing, so its
    coroutine finishes on the first step; the list holds the same objects on every call.
    """
    coroutine = server._request_handlers["tools/list"].handler(None, None)
    try:
        coroutine.send(None)
    except StopIteration as done:
        return list(done.value.tools)
    coroutine.close()
    raise RuntimeError("The SDK's tools/list handler suspended before answering")
