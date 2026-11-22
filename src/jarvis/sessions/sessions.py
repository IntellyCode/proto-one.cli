from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.brain.confirmation import Confirmation
from jarvis.bus.event_bus import EventBus
from jarvis.config.sessions_config import SessionsConfig
from jarvis.sessions.process_check import ProcessCheck
from jarvis.sessions.session_messenger import SessionMessenger
from jarvis.sessions.session_registry import SessionRegistry
from jarvis.sessions.session_tools import SessionTools
from jarvis.sessions.session_transcript import SessionTranscript
from jarvis.sessions.session_watcher import SessionWatcher
from jarvis.watch import DirectoryWatch


class Sessions:
    """The bridge to the owner's Claude Code sessions: its tools and its watcher.

    `read_tools` list and read the sessions; `tools` also message and interrupt them, under the
    rule of `SessionTools`.
    """

    def __init__(
        self,
        config: SessionsConfig,
        bus: EventBus,
        asked: Callable[[], Awaitable[bool]],
        confirm: Callable[[float], Awaitable[Confirmation]],
        owner_label: str,
        window_s: float,
    ) -> None:
        registry = SessionRegistry(config.registry_dir, ProcessCheck())
        messenger = SessionMessenger(registry, owner_label, config.start_wait_s, config.poll_s)
        transcript = SessionTranscript(config.projects_dir)
        self._watcher = SessionWatcher(
            registry,
            transcript,
            bus,
            DirectoryWatch(config.registry_dir, config.debounce_s),
            config.resync_s,
            config.idle_grace_s,
        )
        tools = SessionTools(
            registry,
            messenger,
            self._watcher,
            transcript,
            config.read_max,
            asked,
            confirm,
            owner_label,
            window_s,
        )
        self.read_tools: list[SdkMcpTool[Any]] = tools.read_tools
        self.tools: list[SdkMcpTool[Any]] = tools.tools

    async def run(self) -> None:
        """Watches the sessions until cancelled."""
        await self._watcher.run()
