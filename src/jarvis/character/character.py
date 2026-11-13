import json
import random
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.character.accumulator import Accumulator
from jarvis.character.appraise_pass import AppraisePass
from jarvis.character.character_pass import CharacterPass
from jarvis.character.character_seeder import ALL_STAGES, CharacterSeeder
from jarvis.character.concern_list import ConcernList
from jarvis.character.consistency_check import ConsistencyCheck
from jarvis.character.portrait_pass import PortraitPass
from jarvis.character.probe_suite import ProbeSuite
from jarvis.character.taste_duel import TasteDuel
from jarvis.character.trait_export import TraitExport
from jarvis.config import JarvisConfig
from jarvis.contracts import PersonalityVersion, Trait, TraitRevision
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.turn_log import TurnLog
from jarvis.people.owner_name import OwnerName
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult


class Character:
    """The evolving character layer above the fixed constitution of `core.md`.

    `seed` runs at startup, `appraise` in the end tier, `duel`, `accumulate` and `export` in the
    daily tier, and `weekly` in the weekly tier: the character pass, its verify, the probes on the
    shadow and active versions, and on the first Sunday of a month the portrait. Every method
    returns at once while `character.enabled` is false. The passes read turns and memories through
    `store`, whose `turns` and `memories` are the stores given as `turns` and `memories`. `wikis`
    returns the wiki folders under the root.
    """

    def __init__(
        self,
        store: MemoryStore,
        turns: TurnLog,
        memories: MemoryRepository,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        core: CoreCharacter,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]],
        owner: OwnerName,
        config: JarvisConfig,
        now: Callable[[], float],
        *,
        wikis: Callable[[], list[str]],
    ) -> None:
        rng = random.Random()
        self._store = store
        self._enabled = config.character.enabled
        self._config = config.character
        self._owner = owner
        self._now = now
        self._topics = WikiTopics(
            config.paths.wiki_dir,
            wikis,
            store.embedder,
            config.character.accumulation["cluster_cosine"],
        )
        self._concerns = ConcernList(core, store.personality, owner)
        self._appraise = AppraisePass(store, gateway, prompts, self._concerns, owner, config, now)
        self._duel = TasteDuel(store, gateway, prompts, self._concerns, config, rng, now)
        self._accumulator = Accumulator(store, owner, config, now, self._topics)
        self._character = CharacterPass(
            store,
            gateway,
            prompts,
            core,
            escalate,
            SentenceCheck(gateway, prompts, config.character.verify_budget_usd),
            ConsistencyCheck(self._duel, store.kv, rng),
            owner,
            config,
            now,
        )
        self._probes = ProbeSuite(store, gateway, prompts, core, owner, config, now)
        self._portrait = PortraitPass(store, gateway, prompts, owner, config, now)
        self._export = TraitExport(store, owner, config, now)
        self._seeder = CharacterSeeder(store, core, owner, config, now)

    async def seed(self) -> None:
        """Seeds or re-seeds the traits, and scores a first version as the week-0 baseline."""
        if not self._enabled:
            return
        version = await self._seeder.seed()
        if version is not None and version.probe_scores is None:
            await self._baseline(version)

    async def appraise(self, conversation_id: str) -> None:
        """Appraises one ended conversation."""
        if self._enabled:
            await self._appraise.run(conversation_id)

    async def duel(self) -> None:
        """Runs the daily taste duel."""
        if self._enabled:
            await self._duel.run()

    async def accumulate(self) -> None:
        """Counts the evidence, decays strengths and stores the due list."""
        if self._enabled:
            await self._accumulator.run()

    async def export(self) -> None:
        """Reads the owner's edits of `traits.md` and writes the file anew."""
        if self._enabled:
            await self._export.run()

    async def weekly(self) -> None:
        """Runs the character pass, verify and the probe gate, then the monthly portrait.

        The shadow version becomes `active`, and its traits take their new text, strength and
        stage, when every probe gate passes against the active version and the week-0 baseline;
        otherwise it is `held` and the traits stay as they are, so its candidates stay due. The
        version's probe scores list the failed gates under `failed`. A run without a week-0
        baseline first scores the active version as the baseline. A run without an active
        version waits.
        """
        if not self._enabled:
            return
        personality = self._store.personality
        actives = [v for v in await personality.versions() if v.status == "active"]
        if not actives:
            logger.info("No active personality version yet; the character pass waits")
            return
        active = actives[-1]
        if await self._store.kv.get("character.probe_baseline") is None:
            await self._baseline(active)
        baseline = await self._store.kv.get("character.probe_baseline")
        if baseline is None:
            logger.info("No probe baseline yet; the character pass waits")
            return
        result = await self._character.run()
        if result is not None and result[0].status == "shadow":
            version, activation = result
            active_scores = active.probe_scores or {}
            if "constitution" not in active_scores:
                active_scores = await self._probes.score(active)
            shadow_scores = await self._probes.score(version)
            if active_scores is None or shadow_scores is None:
                logger.info("Probes refused by budget; {} stays shadow", version.version_id)
            else:
                failed = self._probes.failures(shadow_scores, active_scores, json.loads(baseline))
                status = "held" if failed else "active"
                async with self._store.pass_scope(None, None) as scope:
                    await scope.personality.set_version_status(
                        version.version_id, status, {**shadow_scores, "failed": failed}
                    )
                    if not failed:
                        await scope.personality.upsert_traits(activation)
                logger.info("Version {} {}: failed gates {}", version.version_id, status, failed)
        await self._portrait.run()

    async def revert(self) -> PersonalityVersion | None:
        """Reverts the newest active version to its parent, revision by revision.

        Each revision of the version, newest first, restores the earlier text and strength of its
        trait and the stage before the op, as a `revert` revision by `denis` in one new active
        version; the reverted version becomes `reverted`. Returns the new version, or None when
        the newest active version has no parent.
        """
        personality = self._store.personality
        versions = await personality.versions()
        target = [v for v in versions if v.status == "active"][-1]
        if target.parent_version is None:
            return None
        traits = {trait.trait_id: trait for trait in await personality.traits(ALL_STAGES)}
        rows = [
            revision
            for trait_id in traits
            for revision in await personality.revisions(trait_id)
            if revision.rev_id in target.rev_ids
        ]
        now = self._now()
        version_id = f"PV-{len(versions) + 1}"
        before_hash = TraitExport.trait_hash(list(traits.values()))
        reverts = []
        for row in sorted(rows, key=lambda revision: revision.ts, reverse=True):
            trait = traits[row.trait_id]
            restored = trait.model_copy(
                update={
                    "text": trait.text if row.old_text is None else row.old_text,
                    "strength": trait.strength if row.old_strength is None else row.old_strength,
                    "stage": self._stage_before(row, trait),
                    "version": trait.version + 1,
                    "updated_ts": now,
                }
            )
            traits[row.trait_id] = restored
            reverts.append(
                row.model_copy(
                    update={
                        "rev_id": new_id("RV"),
                        "version": restored.version,
                        "op": "revert",
                        "author": "denis",
                        "model": None,
                        "effort": None,
                        "reason": (
                            f"{self._owner.label} asked to go back to {target.parent_version}."
                        ),
                        "old_text": trait.text,
                        "new_text": restored.text,
                        "old_strength": trait.strength,
                        "new_strength": restored.strength,
                        "parent_ids": [row.rev_id],
                        "personality_version": version_id,
                        "before_hash": before_hash,
                        "ts": now,
                        "run_id": None,
                    }
                )
            )
        version = PersonalityVersion(
            version_id=version_id,
            ts=now,
            trait_hash=TraitExport.trait_hash(list(traits.values())),
            block_text=TraitExport.block(list(traits.values()), self._config, self._owner.label),
            rev_ids=[revision.rev_id for revision in reverts],
            probe_scores={"gate": "revert", "restores": target.parent_version},
            status="active",
            parent_version=target.version_id,
        )
        async with self._store.pass_scope(None, None) as scope:
            await scope.personality.upsert_traits([traits[row.trait_id] for row in rows])
            await scope.personality.apply_revisions(reverts, version)
            await scope.personality.set_version_status(target.version_id, "reverted", None)
        logger.info("Reverted {} to {} as {}", target.version_id, target.parent_version, version_id)
        return version

    async def concerns(self) -> str:
        """Returns the rendered concern list."""
        return await self._concerns.render()

    async def interest_page(self, candidates: list[str]) -> str | None:
        """Returns the first candidate page on the interest topic of most learning progress.

        A page is on a topic when its wiki category, declared or nearest by embedding, is a scope
        tag of an active interest trait at the highest `lp_score`; every interest trait at that
        score contributes its tags. Returns None with no active interest or no page on the topic.
        """
        interests = [
            trait
            for trait in await self._store.personality.traits(["active"])
            if trait.family == "interest" and trait.lp_score is not None
        ]
        if not interests:
            return None
        top = max(trait.lp_score for trait in interests)
        tags = {
            tag for trait in interests if trait.lp_score == top for tag in trait.scope_tags
        }
        for page in candidates:
            if await self._topics.topic_for(page) in tags:
                return page
        return None

    async def _baseline(self, version: PersonalityVersion) -> None:
        scores = await self._probes.score(version)
        if scores is None:
            return
        async with self._store.pass_scope(
            None, None, kv={"character.probe_baseline": json.dumps(scores)}
        ) as scope:
            await scope.personality.set_version_status(version.version_id, "active", scores)

    def _stage_before(self, row: TraitRevision, trait: Trait) -> str:
        if row.op in ("adopt", "create"):
            return "candidate"
        if row.op == "fade":
            return "active"
        if row.op == "retire":
            if not row.old_strength:
                return "candidate"
            return "fading" if row.old_strength < self._config.stages["fading_below"] else "active"
        return trait.stage
