import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial

from loguru import logger

from jarvis.character.candidate_decider import CandidateDecider
from jarvis.character.candidate_prompts import CandidatePrompts
from jarvis.character.character_seeder import ALL_STAGES
from jarvis.character.consistency_check import DUEL_FAMILIES, ConsistencyCheck
from jarvis.character.decision_gate import NEW_TRAIT_OPS, REVISION_OPS, DecisionGate
from jarvis.character.trait_export import TraitExport
from jarvis.character.trait_reviser import DAY_S, TraitReviser
from jarvis.config import JarvisConfig
from jarvis.contracts import PersonalityVersion, Trait, TraitRevision
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

type Applied = tuple[list[TraitRevision], dict[str, Trait], str, str]


class CharacterPass:
    """The weekly character pass: Claude decides each due candidate; code gates the result.

    One Sonnet session at effort medium, role `personality`, asks one query per due candidate, in
    order of absolute pressure: the first query carries the constitution, every trait, the duel
    extremes and the humour landing table; each query carries the candidate, every cited
    appraisal and counter-appraisal, its revision history with earlier `decline` reasons and, for
    a new trait of a duel family, the held-out pairs of `ConsistencyCheck`. Each reply is one
    `CandidateDecision`. A change to a `character` trait, a reworded seed, or a change to a trait
    that verify reverted before is flagged; the first flagged decision goes with its record to
    Opus at effort high through the escalation callable, logged, and the answer replaces it;
    later flagged decisions wait for the next week.

    Code then applies, in pressure order: at most `max_revisions_per_week` revisions and
    `max_new_traits_per_week` new traits within `max_active_traits`; a new trait at
    `ADOPT_STRENGTH`; a strength step of `max_strength_step`, seeds kept at `seed_floor`; and,
    for a new trait of a duel family, the consistency check. Every
    refused or declined candidate gets a
    `decline` revision with Claude's reason; a candidate Claude declines starts its cooldown. The
    applied revisions go to `SentenceCheck` under `personality_verify`, and each failure gets a
    `revert` revision. The
    revisions and a `shadow` version of the resulting trait set commit in one `pass_scope`; a run
    with no applied revision writes its version as `held`.
    """

    def __init__(
        self,
        store: MemoryStore,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        core: CoreCharacter,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]],
        verifier: SentenceCheck,
        consistency: ConsistencyCheck,
        owner: OwnerName,
        config: JarvisConfig,
        now: Callable[[], float],
    ) -> None:
        self._store = store
        self._gateway = gateway
        self._core = core
        self._consistency = consistency
        self._verifier = verifier
        self._config = config.character
        self._roles = config.claude.roles
        self._owner = owner
        self._now = now
        self._render = CandidatePrompts(store, core, config.character, owner)
        self._decider = CandidateDecider(
            gateway,
            prompts,
            escalate,
            self._render,
            config.character,
            (config.paths.data_dir / "run" / "personality").resolve(),
        )
        self._gate = DecisionGate(config.character, consistency)
        self._reviser = TraitReviser(config.character, config.claude.roles)

    async def run(self) -> tuple[PersonalityVersion, list[Trait]] | None:
        """Runs the pass and returns its version with the traits it sets on activation.

        Returns None with no write when no candidate is due or the daily `personality` budget is
        spent.
        """
        if not await self._gateway.allows("personality"):
            logger.info("Personality budget spent; the character pass waits")
            return None
        store = self._store
        personality = store.personality
        traits = {trait.trait_id: trait for trait in await personality.traits(ALL_STAGES)}
        due = sorted(
            (
                traits[trait_id]
                for trait_id in json.loads(await store.kv.get("character.due") or "[]")
                if trait_id in traits and traits[trait_id].stage != "retired"
            ),
            key=lambda trait: -abs(trait.pressure),
        )
        if not due:
            logger.info("Character pass: no candidate due")
            return None
        now = self._now()
        job_id = f"character-{datetime.fromtimestamp(now):%Y%m%d}"
        appraisals = {
            appraisal.appraisal_id: appraisal
            for appraisal in await personality.appraisals(
                now - self._config.appraisal["expire_days"] * DAY_S
            )
        }
        histories = {trait.trait_id: await personality.revisions(trait.trait_id) for trait in due}
        needs_pairs = any(t.stage == "candidate" and t.family in DUEL_FAMILIES for t in due)
        pairs = await self._consistency.pairs() if needs_pairs else []
        blocks = [
            self._render.candidate(trait, appraisals, histories[trait.trait_id], pairs)
            for trait in due
        ]
        decisions = await self._decider.decide(blocks, traits, job_id)
        escalated, waiting = await self._decider.escalations(
            due, decisions, blocks, histories, job_id
        )
        decisions.update({k: decision for k, (decision, _) in escalated.items()})
        versions = await personality.versions()
        version_id = f"PV-{len(versions) + 1}"
        before_hash = TraitExport.trait_hash(list(traits.values()))
        after = dict(traits)
        rows: list[TraitRevision] = []
        updates: list[Trait] = []
        applied: list[Applied] = []
        revisions = new_traits = 0
        live = sum(trait.stage in ("seed", "active") for trait in traits.values())
        for k, trait in enumerate(due):
            if k in waiting:
                continue
            decision = decisions[k]
            model, effort, run_id = (
                (self._roles["escalation"], "high", escalated[k][1])
                if k in escalated
                else (self._roles["personality"], "medium", job_id)
            )
            refusal = self._gate.refusal(trait, decision, after)
            if refusal is None:
                refusal = await self._gate.gated(
                    trait, decision, pairs, job_id, revisions, new_traits, live
                )
            if refusal is not None or decision.op == "decline":
                reason = decision.reason if refusal is None else f"{refusal}. {decision.reason}"
                rows.append(
                    self._reviser.row(
                        trait, trait, "decline", reason, model, effort, run_id, version_id,
                        before_hash, now,
                    )
                )
                if refusal is None:
                    cooldown = self._reviser.cooldown(trait, now)
                    after[trait.trait_id] = cooldown
                    updates.append(cooldown)
                logger.info("Character pass declines {}", trait.trait_id)
                logger.debug("Character pass declines {}: {}", trait.trait_id, reason)
                continue
            row = partial(
                self._reviser.row,
                reason=decision.reason,
                model=model,
                effort=effort,
                run_id=run_id,
                version_id=version_id,
                before_hash=before_hash,
                now=now,
            )
            applied_rows, changed = self._reviser.apply(trait, decision, after, row, now)
            text = decision.text or trait.text
            if decision.op == "split":
                text = f"{decision.text} / {decision.split_text}"
            cited = [*trait.appraisal_ids, *trait.counter_ids]
            evidence = "\n".join(self._render.appraisal_lines(cited, appraisals)) or "none"
            applied.append((applied_rows, changed, text, evidence))
            after.update(changed)
            revisions += decision.op in REVISION_OPS
            new_traits += decision.op in NEW_TRAIT_OPS
            live += decision.op in NEW_TRAIT_OPS
        kept, verification_updates = await self._verified(
            applied, traits, after, rows, now, version_id, before_hash, job_id
        )
        updates += verification_updates
        activation = [
            after[trait_id]
            for trait_id in dict.fromkeys(row.trait_id for row in kept)
            if after[trait_id] != traits.get(trait_id)
        ]
        version = PersonalityVersion(
            version_id=version_id,
            ts=now,
            trait_hash=TraitExport.trait_hash(list(after.values())),
            block_text=TraitExport.block(list(after.values()), self._config, self._owner.label),
            rev_ids=[row.rev_id for row in kept],
            probe_scores=None if kept else {"held": "no applied revision"},
            status="shadow" if kept else "held",
            parent_version=next(
                (v.version_id for v in reversed(versions) if v.status == "active"), None
            ),
        )
        async with store.pass_scope(None, None, kv={"character.weekly_ts": str(now)}) as scope:
            await scope.personality.upsert_traits(updates)
            await scope.personality.apply_revisions(rows, version)
        logger.info(
            "Character pass {}: {} candidates, {} kept revisions, version {} {}",
            job_id, len(due), len(kept), version_id, version.status,
        )
        return version, activation

    async def _verified(
        self,
        applied: list[Applied],
        traits: dict[str, Trait],
        after: dict[str, Trait],
        rows: list[TraitRevision],
        now: float,
        version_id: str,
        before_hash: str,
        job_id: str,
    ) -> tuple[list[TraitRevision], list[Trait]]:
        """Appends the verified revisions to `rows` and returns the kept ones and trait updates.

        `after` holds the trait set the pass applied. A revision the verifier leaves unsupported
        restores the earlier trait, or marks a new trait a candidate, and gets a `revert` row.
        """
        verdicts = await self._verifier.check(
            [
                f"{text}\nCited appraisals:\n{evidence}"
                for _, _, text, evidence in applied
            ],
            self._core.sections(["Commitments", "Boundaries"]),
            "",
            job_id,
            rule_prompt="personality_verify",
        )
        kept: list[TraitRevision] = []
        for (applied_rows, changed, _, _), verdict in zip(applied, verdicts, strict=True):
            rows += applied_rows
            if verdict.supported:
                kept += applied_rows
                continue
            for trait_id, trait in changed.items():
                candidate = trait.model_copy(update={"stage": "candidate"})
                after[trait_id] = traits.get(trait_id, candidate)
            rows += [
                self._reviser.revert(row, verdict.evidence, version_id, before_hash, now)
                for row in applied_rows
            ]
            logger.info("Verify reverts {}", applied_rows[0].trait_id)
            logger.debug("Verify reverts {}: {}", applied_rows[0].trait_id, verdict.evidence)
        updates = [
            trait.model_copy(update={"stage": "candidate"})
            for _, changed, _, _ in applied
            for trait_id, trait in changed.items()
            if trait_id not in traits
        ]
        return kept, updates
