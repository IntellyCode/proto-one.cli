from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarvis.config import JarvisConfig
from jarvis.contracts import WorkerTaskRecord
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.skills.learned_skills import LearnedSkills
from jarvis.skills.skill_pass import LAST_KEY
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner

ROOT = Path(__file__).parents[2]
PROMPTS = ROOT / "config" / "prompts"
SKILL = "## The work\nDraft the email."


class FakeTasks:
    """Stand-in for `TaskStore` that serves the records it was given."""

    def __init__(
        self,
        records: list[WorkerTaskRecord] | None = None,
        uses: dict[str, float] | None = None,
    ):
        self.records = records or []
        self.uses = uses or {}

    async def finished_since(self, since_ts: float) -> list[WorkerTaskRecord]:
        """Returns the records it holds."""
        return self.records

    async def type_uses(self) -> dict[str, float]:
        """Returns the latest task start of each type it holds."""
        return self.uses


class FakeBus:
    """Stand-in for `EventBus` that records the events it publishes."""

    def __init__(self):
        self.events: list[Any] = []

    def publish(self, event: Any):
        """Records `event`."""
        self.events.append(event)


class FakeKv:
    """Dict-backed `KvStore`."""

    def __init__(self):
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        """Returns the value stored under `key`, or None when it is absent."""
        return self.values.get(key)

    async def set(self, key: str, value: str):
        """Stores `value` under `key`."""
        self.values[key] = value


def settings(tmp_path: Path, base_config: JarvisConfig) -> JarvisConfig:
    paths = base_config.paths.model_copy(update={"data_dir": tmp_path})
    return base_config.model_copy(update={"paths": paths})


def built(
    tmp_path: Path,
    base_config: JarvisConfig,
    refreshed: list[bool],
    gateway: FakeClaudeGateway | None = None,
    kv: FakeKv | None = None,
) -> LearnedSkills:
    changed = settings(tmp_path, base_config)
    owner_name = owner()
    prompts = PromptLibrary(PROMPTS, tmp_path / "run", owner_name, changed.listen.name)
    memory = SimpleNamespace(
        tasks=FakeTasks(), turns=None, task_messages=None, kv=kv or FakeKv()
    )

    async def refresh():
        refreshed.append(True)

    return LearnedSkills(
        gateway or FakeClaudeGateway(),
        memory,
        FakeBus(),
        owner_name,
        changed,
        prompts,
        None,
        refresh,
        lambda: set(),
    )


def test_the_store_sits_under_the_data_dir_skills_folder(tmp_path: Path, base_config: JarvisConfig):
    learned = built(tmp_path, base_config, [])

    assert learned.store.root == tmp_path / "skills"


def test_the_tools_are_the_three_skill_tools(tmp_path: Path, base_config: JarvisConfig):
    async def check() -> bool:
        return True

    tools = built(tmp_path, base_config, []).tools(check)

    assert [item.name for item in tools] == ["skills", "retire_skill", "restore_skill"]


async def test_learn_with_no_cases_leaves_the_gateway_unopened_and_refreshes(
    tmp_path: Path, base_config: JarvisConfig
):
    gateway = FakeClaudeGateway()
    kv = FakeKv()
    refreshed: list[bool] = []
    learned = built(tmp_path, base_config, refreshed, gateway=gateway, kv=kv)
    gateway.script("skills", [])

    await learned.learn()

    assert gateway.opens == []
    assert LAST_KEY in kv.values
    assert refreshed == [True]
