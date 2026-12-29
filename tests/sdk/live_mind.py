"""System 1's session as the live tests open it: on a scratch folder, with their own tools."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.sdk_session import SdkSession
from jarvis.tools import Access, Tool, Toolset
from tests.fakes import FakeRunSink


async def passing(tool_use_id) -> bool:
    """A gate that lets every tool call run."""
    return True


async def no_context() -> str:
    """The empty context of a query."""
    return ""


async def open_live_mind(
    scratch: Path,
    cwd: Path,
    prompt: Path,
    tools: list[Tool],
    session_id: str,
    *,
    model: str | None = None,
    gate: Callable[[], Awaitable[bool]] = passing,
    rewind: tuple[str, str] | None = None,
) -> SdkSession:
    """Opens System 1's session with `tools` in its `jarvis` server, on `model` when given."""
    claude = JarvisConfig.load(Path("config/jarvis.yaml")).claude
    if model is not None:
        claude = claude.model_copy(update={"roles": {**claude.roles, "responder": model}})
    gateway = ClaudeGateway(
        claude,
        FakeRunSink(),
        EventBus(asyncio.get_running_loop()),
        access=Access([cwd], [], ["**/.env"]),
    )
    return await gateway.open_mind(
        "live",
        effort="low",
        system_prompt=prompt,
        cwd=cwd,
        toolset=Toolset(tools, 60.0),
        read_files=False,
        add_dirs=[],
        settings=scratch / "live.settings.json",
        session_id=session_id,
        prompt_context=no_context,
        gate=gate,
        thinking="disabled",
        tool_search=False,
        plugins=[],
        mcp_servers={},
        chrome=None,
        rewind=rewind,
    )
