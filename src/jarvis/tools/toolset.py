import asyncio
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from claude_agent_sdk import McpSdkServerConfig, SdkMcpTool, ToolAnnotations, create_sdk_mcp_server
from loguru import logger
from mcp.types import Tool as ListedTool

from jarvis.tools.act import Act
from jarvis.tools.reply import text
from jarvis.tools.tool import Run, Tool

ALWAYS_LOADED = "anthropic/alwaysLoad"
"""The `_meta` key that loads a tool's schema with every session instead of behind ToolSearch."""
_ANY_ARGUMENTS = {"type": "object", "properties": {}}


class Toolset:
    """Tools ready to serve, each wrapped once with a time limit, its errors and a log line.

    A call that runs past `timeout_s` seconds is cancelled and answers `The tool stopped after
    <n> s`. A `ValueError`, `RuntimeError` or `TimeoutError` answers its message, and any other
    exception `The tool failed: <error>`, logged with its traceback. Each of these, and a result
    the tool marks itself, carries `is_error`. A tool with an `Args` class receives its instance,
    and arguments it refuses answer its sentence. Each call logs one DEBUG line, `Tool returned:
    name= outcome= took_s=`, with the outcome `ok`, `failed` or `stopped`. `heard` receives the
    name, arguments and text of each call that answered: every outcome except a stop and an
    unexpected exception. `wrapped` holds the SDK tools as served, in the order of `tools`.
    A name belongs to one tool, since servers and approvals go by name.
    """

    def __init__(
        self,
        tools: Sequence[Tool],
        timeout_s: float | None,
        heard: Callable[[str, dict[str, Any], str], None] | None = None,
        always_loaded: frozenset[str] = frozenset(),
    ):
        """Wraps `tools`.

        Args:
            tools: The tools, in the order the server lists them.
            timeout_s: The seconds one call may run; None leaves calls unbounded.
            heard: Receives each answered call.
            always_loaded: The names whose schemas load with every session; a name served by no
                tool is logged and skipped.

        Raises:
            ValueError: Two tools share a name.
        """
        self.tools = list(tools)
        if shared := sorted(name for name, n in Counter(self.names()).items() if n > 1):
            raise ValueError(f"Two tools are named {', '.join(shared)}")
        self._timeout_s = timeout_s
        self._heard = heard
        for name in sorted(always_loaded - set(self.names())):
            logger.debug("Always-loaded tool {} is served by no tool in this run", name)
        self._always_loaded = always_loaded
        self.wrapped = [
            SdkMcpTool(
                name=tool.name,
                description=tool.description,
                input_schema=tool.input_schema(),
                handler=self._wrap(tool),
                annotations=_annotations(tool),
            )
            for tool in self.tools
        ]

    def names(self, *acts: Act) -> list[str]:
        """Returns the names of the tools of `acts`, or of every tool, in server order."""
        return [tool.name for tool in self.tools if not acts or tool.act in acts]

    def for_agents(self) -> "Toolset":
        """Returns the set of the tools agents hold, under the same time limit."""
        return Toolset([tool for tool in self.tools if tool.agents], self._timeout_s)

    def server(self, name: str, *acts: Act) -> McpSdkServerConfig:
        """Returns a new in-process MCP server `name` with the tools of `acts`, or every tool."""
        served = set(self.names(*acts))
        # The SDK checks each call against the schema it is given, so a tool with an `Args` class
        # registers an open one and words its refusals itself; the list serves the true schema.
        modelled = {t.name: t.input_schema() for t in self.tools if not isinstance(t.schema, dict)}
        tools = [
            replace(t, input_schema=_ANY_ARGUMENTS) if t.name in modelled else t
            for t in self.wrapped
            if t.name in served
        ]
        config = create_sdk_mcp_server(name, tools=tools)
        for listed in _listed_tools(config["instance"]):
            if listed.name in modelled:
                listed.input_schema = modelled[listed.name]
            if listed.name in self._always_loaded:
                listed.meta = {**(listed.meta or {}), ALWAYS_LOADED: True}
        return config

    def _wrap(self, tool: Tool) -> Run:
        async def run(args: dict[str, Any]) -> dict[str, Any]:
            started_ts = time.monotonic()
            outcome, heard = "failed", True
            try:
                async with asyncio.timeout(self._timeout_s) as limit:
                    result = await tool.run(tool.arguments(args))
                if isinstance(result, str):
                    result = text(result)
                if not result.get("is_error"):
                    outcome = "ok"
            except Exception as error:
                if isinstance(error, TimeoutError) and limit.expired():
                    outcome, heard = "stopped", False
                    result = _failure(f"The tool stopped after {self._timeout_s:g} s")
                    logger.warning("Tool {} stopped after {:g} s", tool.name, self._timeout_s)
                elif isinstance(error, ValueError | RuntimeError | TimeoutError):
                    result = _failure(str(error) or f"The tool stopped: {type(error).__name__}")
                    logger.opt(exception=error).debug("Tool {} refused: {}", tool.name, error)
                else:
                    heard = False
                    result = _failure(f"The tool failed: {error}")
                    logger.opt(exception=error).error("Tool {} raised", tool.name)
            logger.debug(
                "Tool returned: name={} outcome={} took_s={:.2f}",
                tool.name,
                outcome,
                time.monotonic() - started_ts,
            )
            if heard and self._heard is not None:
                self._heard(tool.name, args, _reply(result))
            return result

        return run


def _annotations(tool: Tool) -> ToolAnnotations | None:
    if tool.act is Act.SEND:
        return ToolAnnotations(destructiveHint=True, openWorldHint=True)
    return ToolAnnotations(readOnlyHint=True) if tool.reads else None


def _failure(message: str) -> dict[str, Any]:
    return {**text(message), "is_error": True}


def _reply(result: dict[str, Any]) -> str:
    return "\n".join(part["text"] for part in result["content"] if part["type"] == "text")


def _listed_tools(server: Any) -> list[ListedTool]:
    """Returns the tool objects the SDK built for `server` and serves from its `tools/list`.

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
