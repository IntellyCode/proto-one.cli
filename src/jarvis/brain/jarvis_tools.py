from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from claude_agent_sdk import McpSdkServerConfig, SdkMcpTool, create_sdk_mcp_server, tool
from loguru import logger

from jarvis.contracts import ListeningPort
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text


class JarvisTools:
    """The in-process MCP server `jarvis` with System 1's tools.

    `mute`, present with a listening port, closes the listening gate after a false wake or at a
    request to stop listening. `extra` tools are served beside it: the Mac, screen,
    transcription, reload and Claude Code session tools and the send gate. Every call logs one
    INFO line, `Tool <name> returned: <text>`, with the first 300 characters of its result text.
    A handler that raises is logged with its traceback at ERROR and answers `The tool failed:
    <error>` with `is_error`, which marks the call failed;
    `on_action` hears successful calls only, as `on_action(name, args, result)` with the text of
    the result. Every call runs at once. `judged` names the tools the permission
    classifier judges under `claude.permissions: auto`; `judged` lists those of them served.
    """

    def __init__(
        self,
        on_action: Callable[[str, dict[str, Any], str], None],
        listening: ListeningPort | None = None,
        extra: Sequence[SdkMcpTool[Any]] = (),
        judged: frozenset[str] = frozenset(),
    ):
        self._on_action = on_action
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

    def _run(
        self, name: str, handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
    ) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
        """Returns `handler` reported through `on_action`."""

        async def run(args: dict[str, Any]) -> dict[str, Any]:
            try:
                result = await handler(args)
            except Exception as exc:
                logger.exception("Tool {} raised with {}", name, args)
                failed = {**text(f"The tool failed: {exc}"), "is_error": True}
                logger.info("Tool {} returned: {}", name, _result_text(failed)[:300])
                return failed
            reply = _result_text(result)
            logger.info("Tool {} returned: {}", name, reply[:300])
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
        """Returns a new in-process MCP server named `jarvis` carrying the tools."""
        return create_sdk_mcp_server("jarvis", tools=self.tools)

    async def _mute(self, args: dict[str, Any]) -> dict[str, Any]:
        logger.info("Mind mutes itself: the speech is meant for someone else")
        self._listening.request_mute("said_for_else")
        return text("Listening stops when this reply ends; the reply ends here.")


def _result_text(result: dict[str, Any]) -> str:
    return "\n".join(part["text"] for part in result["content"] if part["type"] == "text")
