import asyncio
from pathlib import Path

import pytest
from claude_agent_sdk import SdkMcpTool, tool

from jarvis.agents import Agents
from jarvis.bus import EventBus
from jarvis.config.access_config import AccessConfig
from jarvis.config.agents_config import AgentsConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import StandingSections
from jarvis.sdk.tool_reply import text
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.skills.skills import Skills
from tests.agents.fakes import FakeAgentGateway
from tests.fakes.owner import owner

PROMPTS = Path(__file__).parents[2] / "config" / "prompts"
MEMORY = (
    "# What I know\n\n## Facts\n- Likes tea.\n\n## Standing preferences\n- Short answers.\n\n"
    "## Recent\n- Yesterday.\n\n## Mistakes\n- none\n"
)


DEFAULTS = "- when muting: say nothing.\n"


def standing(root: Path, memory: str = MEMORY) -> StandingSections:
    """Returns the standing sections over the memory `memory` and the defaults under `root`."""
    (root / "memory").mkdir(parents=True, exist_ok=True)
    (root / "memory" / "MEMORY.md").write_text(memory)
    (root / "preferences.md").write_text(DEFAULTS)
    folder = MemoryFolder(root / "memory", root / "skills", 10_000)
    return StandingSections(folder, root / "preferences.md", owner())


async def noop(args: dict) -> dict:
    return text("ok")


def mac_tools() -> list[SdkMcpTool]:
    schema = {"type": "object", "properties": {}}
    names = ("calendar_events", "mail_send", "safari_click", "type_text", "mail_read")
    return [tool(name, name, schema)(noop) for name in names]


class Rig:
    """An `Agents` over the fake gateway and a scratch data folder."""

    def __init__(self, tmp_path: Path, **config: object):
        loop = asyncio.get_running_loop()
        self.paths = PathsConfig(
            data_dir=tmp_path / "data",
            models_dir=tmp_path / "models",
            config_dir=tmp_path / "config",
            wiki_dir=tmp_path / "root",
        )
        self.paths.wiki_dir.mkdir(parents=True)
        self.bus = EventBus(loop)
        self.gateway = FakeAgentGateway()
        self.conversation = "C1"
        self.config = AgentsConfig(**config)
        self.skills = Skills(Path("/absent"), None)
        self.tool_timeout_s = 60.0
        self.make()

    def make(self) -> None:
        """Builds and loads a new `Agents` over the same data folder."""
        run = self.paths.data_dir / "run"
        self.agents = Agents(
            self.config,
            self.paths,
            self.gateway,
            self.bus,
            owner(),
            PromptLibrary(PROMPTS, run, owner(), "Jarvis"),
            self.skills,
            standing(self.paths.data_dir.parent / "standing"),
            WorkerPolicy(AccessConfig(deny_read=["~/.ssh/**"]), self.paths, run),
            mac_tools,
            lambda: self.conversation,
            "Jarvis",
            [],
            self.tool_timeout_s,
        )
        self.agents.load()


@pytest.fixture
async def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)
