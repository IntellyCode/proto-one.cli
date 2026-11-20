from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory.memory_store import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.skills.learned_skill_store import LearnedSkillStore
from jarvis.skills.skill_pass import SkillPass
from jarvis.skills.skill_tools import SkillTools
from jarvis.skills.skill_verify import SkillVerify
from jarvis.skills.task_evidence import TaskEvidence
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult


class LearnedSkills:
    """The learned skills' store, System 1's three skill tools and the skill pass.

    `store` is the learned skill store under `data/skills`, `tools` returns System 1's tools
    `skills`, `retire_skill` and `restore_skill`, and `learn` is the skill pass, a daily
    maintenance job. `refresh` reads the skill lists again and runs after the pass and after
    every retire and restore. `owner_names` returns the names of the owner's skills, which the
    pass keeps apart from the names it writes and the tools leave untouched.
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
        refresh: Callable[[], Awaitable[None]],
        owner_names: Callable[[], set[str]],
        owner_menu: Callable[[], str] = lambda: "",
    ):
        zone = config.time.zone
        self.store = LearnedSkillStore(config.paths.data_dir / "skills")
        self._owner = owner
        self._zone = zone
        self._refresh = refresh
        self._owner_names = owner_names
        evidence = TaskEvidence(
            memory.tasks, memory.turns, memory.task_messages, config.skills, zone, owner
        )
        self._pass = SkillPass(
            gateway,
            self.store,
            evidence,
            SkillVerify(
                SentenceCheck(gateway, prompts, config.sleep.check_budget_usd),
                evidence,
                owner,
                config.skills,
            ),
            memory.kv,
            bus,
            config.skills,
            lambda: prompts.file("skill_pass"),
            config.paths.data_dir / "run",
            escalate,
            zone,
            owner_names,
            owner_menu,
        )

    def tools(self, check: Callable[[], Awaitable[bool]]) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding System 1's three skill tools."""
        return SkillTools(
            self.store, self._owner, check, self._zone, self._refresh, self._owner_names
        ).tools

    async def learn(self):
        """Runs the skill pass and reads the skills again."""
        await self._pass.run()
        await self._refresh()
