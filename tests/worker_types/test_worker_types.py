from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarvis.config import JarvisConfig
from jarvis.contracts import WorkerTaskRecord
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.worker_types.skill_pass import LAST_KEY
from jarvis.worker_types.worker_types import WorkerTypes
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
    gateway: FakeClaudeGateway | None = None,
    kv: FakeKv | None = None,
    uses: dict[str, float] | None = None,
) -> WorkerTypes:
    changed = settings(tmp_path, base_config)
    owner_name = owner()
    prompts = PromptLibrary(PROMPTS, tmp_path / "run", owner_name, changed.listen.name)
    memory = SimpleNamespace(
        tasks=FakeTasks(uses=uses), turns=None, task_messages=None, kv=kv or FakeKv()
    )
    return WorkerTypes(
        gateway or FakeClaudeGateway(), memory, FakeBus(), owner_name, changed, prompts, None
    )


def seeded(types: WorkerTypes, count: int) -> None:
    for index in range(count):
        types.store.create(
            f"kind-{index:02d}",
            f"Kind {index}",
            f"When line {index}.",
            SKILL,
            [],
            100.0 + index,
        )


def test_menu_with_no_types_names_the_folder(tmp_path: Path, base_config: JarvisConfig):
    types = built(tmp_path, base_config)

    assert types.menu() == (
        "## My worker types\n"
        f"None yet; the skill pass makes them in {tmp_path / 'worker_types'} from work Denis "
        "asks for again and again."
    )


async def test_menu_lists_fifty_types_and_counts_the_rest(
    tmp_path: Path, base_config: JarvisConfig
):
    types = built(tmp_path, base_config)
    seeded(types, 52)
    await types.refresh()

    lines = types.menu().split("\n")

    assert lines[0] == "## My worker types"
    assert lines[1] == (
        "How Denis wants his repeating kinds of work done, learned from his corrections, in "
        f"{tmp_path / 'worker_types'};"
    )
    assert lines[3:53] == [
        f"- kind-{index:02d}: When line {index}." for index in range(51, 1, -1)
    ]
    assert lines[53] == "2 more; `worker_types` lists every type."
    assert len(lines) == 54


async def test_menu_lists_the_most_recently_used_type_first(
    tmp_path: Path, base_config: JarvisConfig
):
    types = built(tmp_path, base_config, uses={"kind-00": 900.0})
    seeded(types, 3)
    await types.refresh()

    assert types.menu().split("\n")[3] == "- kind-00: When line 0."


async def test_menu_puts_a_multi_line_when_on_one_line(
    tmp_path: Path, base_config: JarvisConfig
):
    types = built(tmp_path, base_config)
    (types.store.root / "multi").mkdir(parents=True)
    (types.store.root / "multi" / "SKILL.md").write_text(
        "---\nname: Multi\nwhen: |\n  Drafting an email.\n  From his notes.\n---\nDraft it.\n"
    )
    await types.refresh()

    assert "- multi: Drafting an email. From his notes." in types.menu().split("\n")


async def test_section_of_an_active_type_is_the_worker_section(
    tmp_path: Path, base_config: JarvisConfig
):
    types = built(tmp_path, base_config)
    types.store.create("email-drafts", "Email drafts", "Drafting an email.", SKILL, [], 100.0)
    await types.refresh()

    section = types.section("email-drafts")

    assert section.startswith("## Your way of working: Email drafts")
    assert "Draft the email." in section


async def test_section_of_a_retired_or_missing_type_is_none(
    tmp_path: Path, base_config: JarvisConfig
):
    types = built(tmp_path, base_config)
    types.store.create("email-drafts", "Email drafts", "Drafting an email.", SKILL, [], 100.0)
    types.store.retire("email-drafts", "Too slow.")
    await types.refresh()

    assert types.section("email-drafts") is None
    assert types.section("ghost") is None


async def test_admit_returns_an_active_slug_and_names_each_refusal(
    tmp_path: Path, base_config: JarvisConfig
):
    types = built(tmp_path, base_config)
    types.store.create("email-drafts", "Email drafts", "Drafting an email.", SKILL, [], 100.0)
    types.store.create("old-way", "Old way", "The old way.", SKILL, [], 200.0)
    types.store.retire("old-way", "Too slow.")
    await types.refresh()

    assert types.admit("email-drafts") == ("email-drafts", None)
    assert types.admit("ghost") == (
        None,
        "No active worker type is called ghost; the task runs without one.",
    )
    assert types.admit("old-way") == (
        None,
        "No active worker type is called old-way; the task runs without one.",
    )


async def test_learn_with_no_cases_leaves_the_gateway_unopened(
    tmp_path: Path, base_config: JarvisConfig
):
    gateway = FakeClaudeGateway()
    kv = FakeKv()
    types = built(tmp_path, base_config, gateway=gateway, kv=kv)
    gateway.script("skills", [])

    await types.learn()

    assert gateway.opens == []
    assert LAST_KEY in kv.values
