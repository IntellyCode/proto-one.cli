from collections.abc import Callable, Sequence
from typing import Any

from loguru import logger

from jarvis.contracts import ListeningPort
from jarvis.tools import Act, Tool, Toolset
from jarvis.tools.reply import EMPTY_SCHEMA, text


class JarvisTools(Toolset):
    """System 1's tools, the in-process MCP server `jarvis`.

    `mute`, present with a listening port, closes the listening gate after a false wake or at a
    request to stop listening. `extra` tools are served beside it: the speak, Mac, screen,
    reload, memory, agent and Claude Code session tools. `on_action` hears each answered call as
    `on_action(name, args, result)`; `tool_timeout_s` bounds each call. `always_loaded` names the
    tools whose schemas load with every session.
    """

    def __init__(
        self,
        on_action: Callable[[str, dict[str, Any], str], None],
        tool_timeout_s: float,
        listening: ListeningPort | None = None,
        extra: Sequence[Tool] = (),
        always_loaded: frozenset[str] = frozenset(),
    ):
        self._listening = listening
        mute = [
            Tool(
                "mute",
                "Stops you listening at the end of this reply.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._mute,
            )
        ]
        super().__init__(
            [*([] if listening is None else mute), *extra],
            tool_timeout_s,
            heard=on_action,
            always_loaded=always_loaded,
        )

    async def _mute(self, args: dict[str, Any]) -> dict[str, Any]:
        logger.debug("Mind mutes itself: reason=said_for_else")
        self._listening.request_mute("said_for_else")
        return text("Listening stops when this reply ends; the reply ends here.")
