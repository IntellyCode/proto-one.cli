from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.bus.event_bus import EventBus
from jarvis.config.sessions_config import SessionsConfig
from jarvis.sessions.process_check import ProcessCheck
from jarvis.sessions.session_messenger import SessionMessenger
from jarvis.sessions.session_registry import SessionRegistry
from jarvis.sessions.session_tools import SessionTools
from jarvis.sessions.session_transcript import SessionTranscript
from jarvis.sessions.session_watcher import SessionWatcher


class Sessions:
    """The bridge to the owner's Claude Code sessions: its tools and its watcher."""

    def __init__(self, config: SessionsConfig, bus: EventBus) -> None:
        registry = SessionRegistry(config.registry_dir, ProcessCheck())
        messenger = SessionMessenger(registry, config.start_wait_s, config.poll_s)
        self.tools: list[SdkMcpTool[Any]] = SessionTools(registry, messenger).tools
        self._watcher = SessionWatcher(
            registry, SessionTranscript(config.projects_dir), bus, config.poll_s
        )

    async def run(self) -> None:
        """Watches the sessions until cancelled."""
        await self._watcher.run()
