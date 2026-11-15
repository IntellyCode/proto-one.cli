import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from zoneinfo import ZoneInfo

from claude_agent_sdk import SdkMcpTool
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory.memory_store import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.worker_types.prompt_value import clip
from jarvis.worker_types.skill_pass import SkillPass
from jarvis.worker_types.skill_verify import SkillVerify
from jarvis.worker_types.task_evidence import TaskEvidence
from jarvis.worker_types.worker_type import WorkerType
from jarvis.worker_types.worker_type_store import WorkerTypeStore
from jarvis.worker_types.worker_type_tools import WorkerTypeTools
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

MENU_WHEN_CHARS = 200
REFRESH_S = 60.0


class WorkerTypes:
    """Worker types: the store, System 1's menu and tools, the worker's section and the skill pass.

    `menu` is the session prompt section that lists the active types, `section` the worker
    system prompt section of an active type, `admit` the type a new task carries with the line
    its starter reads, `tools` System 1's three tools, and `learn` the skill pass, a daily
    maintenance job. All three read a cached list of the types, which `refresh` reads again off
    the event loop and `run` refreshes every `REFRESH_S` seconds. The list starts empty and fills
    at the first refresh.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        memory: MemoryStore,
        bus: EventBus,
        owner: OwnerName,
        config: JarvisConfig,
        prompts: PromptLibrary,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]] | None,
    ):
        zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)
        self.store = WorkerTypeStore(
            config.paths.data_dir / "worker_types", config.worker_types.max_skill_chars
        )
        self._owner = owner
        self._name = config.listen.name
        self._menu_max = config.worker_types.menu_max
        self._zone = zone
        self._tasks = memory.tasks
        self._kinds: list[WorkerType] = []
        self._uses: dict[str, float] = {}
        evidence = TaskEvidence(
            memory.tasks, memory.turns, memory.task_messages, config.worker_types, zone, owner
        )
        self._pass = SkillPass(
            gateway,
            self.store,
            evidence,
            SkillVerify(
                SentenceCheck(gateway, prompts, config.sleep.check_budget_usd),
                evidence,
                owner,
                config.worker_types,
            ),
            memory.kv,
            bus,
            config.worker_types,
            lambda: prompts.file("skill_pass"),
            config.paths.data_dir / "run",
            escalate,
            zone,
        )

    async def refresh(self):
        """Reads the type folders off the event loop and each type's latest task start."""
        self._kinds = await asyncio.to_thread(self.store.all)
        self._uses = await self._tasks.type_uses()

    async def run(self):
        """Refreshes the types every `REFRESH_S` seconds, forever."""
        while True:
            await self.refresh()
            await asyncio.sleep(REFRESH_S)

    def menu(self) -> str:
        """Returns the session prompt section listing the active types.

        The types run most recently used first, then latest revised, and each `when` sits on
        one line.
        """
        active = sorted(
            (kind for kind in self._kinds if not kind.retired),
            key=lambda kind: -self._uses.get(kind.slug, 0.0),
        )
        if not active:
            return (
                "## My worker types\n"
                f"None yet; the skill pass makes them in {self.store.root} from work "
                f"{self._owner.label} asks for again and again."
            )
        lines = [
            "## My worker types",
            f"How {self._owner.label} wants his repeating kinds of work done, learned from his "
            f"corrections, in {self.store.root};",
            "name one as `worker_type` when you start a task of its kind.",
        ]
        lines.extend(
            f"- {kind.slug}: {clip(' '.join(kind.when.split()), MENU_WHEN_CHARS)}"
            for kind in active[: self._menu_max]
        )
        more = len(active) - self._menu_max
        if more > 0:
            lines.append(f"{more} more; `worker_types` lists every type.")
        return "\n".join(lines)

    def section(self, slug: str) -> str | None:
        """Returns the worker system prompt section of the active type `slug`."""
        kind = next((kind for kind in self._kinds if kind.slug == slug), None)
        if kind is None or kind.retired:
            logger.info("Worker type {} is gone or retired; the task runs without it", slug)
            return None
        return kind.section(self._owner.label, self._name)

    def admit(self, slug: str) -> tuple[str | None, str | None]:
        """Returns the active type `slug` and None, or None and the line its starter reads."""
        kind = next((kind for kind in self._kinds if kind.slug == slug), None)
        if kind is None or kind.retired:
            return None, f"No active worker type is called {slug}; the task runs without one."
        return slug, None

    def tools(self, check: Callable[[], Awaitable[bool]]) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding System 1's three worker type tools."""
        return WorkerTypeTools(self.store, self._owner, check, self._zone, self.refresh).tools

    async def learn(self):
        """Runs the skill pass and reads the types again."""
        await self._pass.run()
        await self.refresh()
