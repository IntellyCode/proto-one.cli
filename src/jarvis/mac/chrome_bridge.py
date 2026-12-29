import asyncio
import json
from collections.abc import Mapping
from pathlib import Path

from loguru import logger
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from jarvis.mac.app_launcher import POLL_S


class ChromeBridge:
    """Reads the browsers registered on the Claude in Chrome bridge through the bundled CLI.

    `listed(deadline_s)` starts `<cli> --claude-in-chrome-mcp` with `env` added to the process
    environment, initializes it as an MCP stdio server and calls `list_connected_browsers` every
    `poll_s` seconds. It returns True when an entry with `isLocal` true appears and False when
    `deadline_s` passes first. The process closes on every exit. A failed start or call logs one
    warning and counts as a poll without the browser. The check makes no model call; the CLI
    holds the login and Jarvis code reads and sends no token.
    """

    def __init__(self, cli: Path, env: Mapping[str, str], poll_s: float = POLL_S):
        self._params = StdioServerParameters(
            command=str(cli), args=["--claude-in-chrome-mcp"], env=dict(env)
        )
        self._poll_s = poll_s

    async def listed(self, deadline_s: float) -> bool:
        """Returns whether the local browser is listed on the bridge within `deadline_s`."""
        try:
            async with asyncio.timeout(deadline_s):
                while True:
                    try:
                        if await self._poll():
                            return True
                    except Exception as error:
                        logger.warning("Chrome bridge listing failed: {}", error)
                    await asyncio.sleep(self._poll_s)
        except TimeoutError:
            return False

    async def _poll(self) -> bool:
        async with stdio_client(self._params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                while True:
                    result = await session.call_tool("list_connected_browsers", {})
                    if any(_local(item.text) for item in result.content if item.type == "text"):
                        return True
                    await asyncio.sleep(self._poll_s)


def _local(text: str) -> bool:
    try:
        entries = json.loads(text)
    except ValueError:
        return False
    return any(isinstance(entry, dict) and entry.get("isLocal") is True for entry in entries)
