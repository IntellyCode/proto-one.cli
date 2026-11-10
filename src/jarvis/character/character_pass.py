import json
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial

from loguru import logger

from jarvis.character.candidate_decision import CandidateDecision
from jarvis.character.character_seeder import ALL_STAGES
from jarvis.character.consistency_check import ConsistencyCheck
from jarvis.character.drift_lexicon import DriftLexicon
from jarvis.character.taste_duel import Pair
from jarvis.character.trait_export import LIVE_STAGES, TraitExport
from jarvis.config import JarvisConfig
from jarvis.contracts import Appraisal, PersonalityVersion, SignalLine, Trait, TraitRevision
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

ADOPT_STRENGTH = 0.5
MAX_EXAMPLE_WORDS = 25
BTL_EXTREMES = 10
DAY_S = 86_400.0
DUEL_FAMILIES = frozenset({"taste_ideas", "taste_writing", "humour_finds_funny"})
TEXT_OPS = frozenset({"adopt", "reword", "merge", "split"})
REVISION_OPS = frozenset({"reword", "strengthen", "weaken", "merge", "split"})
NEW_TRAIT_OPS = frozenset({"adopt", "split"})
EPISTEMIC = re.compile(
    r"\b(agree\w*|disagree\w*|defer\w*|confiden\w*|certain\w*|cit(e|es|ed|ing|ation|ations)|"
    r"sources?|true|truth\w*|facts?|correct\w*)\b",
    re.IGNORECASE,
)
REPLY_FORMAT = (
    'Reply with exactly one JSON object: {"trait_id": "<id>", "recognise": "like" | "dislike" | '
    '"neither", "op": "adopt" | "reword" | "strengthen" | "weaken" | "merge" | "split" | '
    '"decline", "text": "<the trait in my own words>" | null, "example": "<one example>" | null, '
    '"reason": "<one or two sentences quoting the record>", "target_id": "<id>" | null, '
    '"split_text": "<second trait>" | null, "scope_tags": [], "predictions": {"P1": "A"}}.'
)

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
    `ADOPT_STRENGTH`; a strength step of `max_strength_step`, seeds kept at `seed_floor`; at most
    `max_trait_words` words; the epistemic lock `EPISTEMIC`; the drift lexicon; and, for a new
    trait of a duel family, the consistency check. Every refused or declined candidate gets a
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
        lexicon: DriftLexicon,
        owner: OwnerName,
        config: JarvisConfig,
        now: Callable[[], float],
    ):
        self._store = store
        self._gateway = gateway
        self._prompts = prompts
        self._core = core
        self._escalate = escalate
        self._verifier = verifier
        self._consistency = consistency
        self._lexicon = lexicon
        self._config = config.character
        self._roles = config.claude.roles
        self._owner = owner
        self._cwd = (config.paths.data_dir / "run" / "personality").resolve()
        self._now = now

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
            self._candidate(trait, appraisals, histories[trait.trait_id], pairs) for trait in due
        ]
        decisions = await self._decide(blocks, traits, job_id)
        escalated, waiting = await self._escalations(due, decisions, blocks, histories, job_id)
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
        limits = self._config.rate_limits
        for k, trait in enumerate(due):
            if k in waiting:
                continue
            decision = decisions[k]
            model, effort, run_id = (
                (self._roles["escalation"], "high", escalated[k][1])
                if k in escalated
                else (self._roles["personality"], "medium", job_id)
            )
            refusal = self._refusal(trait, decision, after)
            if refusal is None and decision.op in NEW_TRAIT_OPS:
                if new_traits >= limits["max_new_traits_per_week"]:
                    refusal = "Rate limit: this week's new trait went to more pressure"
                elif live >= limits["max_active_traits"]:
                    refusal = f"Rate limit: {live} live traits"
            if refusal is None and decision.op in REVISION_OPS:
                if revisions >= limits["max_revisions_per_week"]:
                    refusal = "Rate limit: this week's revisions went to more pressure"
            if refusal is None and decision.op == "adopt" and trait.family in DUEL_FAMILIES:
                predicted = [
                    None
                    if f"P{n}" not in decision.predictions
                    else (a.id if decision.predictions[f"P{n}"] == "A" else b.id)
                    for n, (a, b) in enumerate(pairs, 1)
                ]
                agreement = (
                    await self._consistency.agreement(pairs, predicted, job_id) if pairs else 0
                )
                if not ConsistencyCheck.passes(agreement):
                    refusal = f"Consistency: {agreement} of {len(pairs)} held-out pairs predicted"
            if refusal is not None or decision.op == "decline":
                reason = decision.reason if refusal is None else f"{refusal}. {decision.reason}"
                rows.append(
                    self._row(trait, trait, "decline", reason, model, effort, run_id, version_id,
                              before_hash, now)
                )
                if refusal is None:
                    cooldown = self._cooldown(trait, now)
                    after[trait.trait_id] = cooldown
                    updates.append(cooldown)
                logger.info("Character pass declines {}: {}", trait.trait_id, reason)
                continue
            row = partial(
                self._row,
                reason=decision.reason,
                model=model,
                effort=effort,
                run_id=run_id,
                version_id=version_id,
                before_hash=before_hash,
                now=now,
            )
            applied_rows, changed = self._apply(trait, decision, after, row, now)
            text = decision.text or trait.text
            if decision.op == "split":
                text = f"{decision.text} / {decision.split_text}"
            cited = [*trait.appraisal_ids, *trait.counter_ids]
            evidence = "\n".join(_appraisals(cited, appraisals)) or "none"
            applied.append((applied_rows, changed, text, evidence))
            after.update(changed)
            revisions += decision.op in REVISION_OPS
            new_traits += decision.op in NEW_TRAIT_OPS
            live += decision.op in NEW_TRAIT_OPS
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
                self._revert(row, verdict.evidence, version_id, before_hash, now)
                for row in applied_rows
            ]
            logger.info("Verify reverts {}: {}", applied_rows[0].trait_id, verdict.evidence)
        updates += [
            trait.model_copy(update={"stage": "candidate"})
            for _, changed, _, _ in applied
            for trait_id, trait in changed.items()
            if trait_id not in traits
        ]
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

    async def _decide(
        self, blocks: list[str], traits: dict[str, Trait], job_id: str
    ) -> dict[int, CandidateDecision]:
        self._cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            "personality",
            "medium",
            job_id,
            system_prompt=self._prompts.file("personality_character"),
            cwd=self._cwd,
            max_turns=1,
            max_budget_usd=self._config.weekly_budget_usd,
        )
        decisions = {}
        try:
            for k, block in enumerate(blocks):
                prompt = f"{await self._header(traits)}\n{block}" if k == 0 else block
                text, _ = await session.text(prompt)
                decisions[k] = JsonReply.parse(text, CandidateDecision)
        finally:
            await session.close()
        return decisions

    async def _escalations(
        self,
        due: list[Trait],
        decisions: dict[int, CandidateDecision],
        blocks: list[str],
        histories: dict[str, list[TraitRevision]],
        job_id: str,
    ) -> tuple[dict[int, tuple[CandidateDecision, str]], set[int]]:
        escalated: dict[int, tuple[CandidateDecision, str]] = {}
        waiting: set[int] = set()
        for k, trait in enumerate(due):
            decision = decisions[k]
            flagged = decision.op != "decline" and (
                trait.family == "character"
                or (trait.stage == "seed" and decision.op == "reword")
                or any(
                    r.op == "revert" and r.author == "personality:verify"
                    for r in histories[trait.trait_id]
                )
            )
            if not flagged:
                continue
            if escalated or waiting:
                waiting.add(k)
                logger.info("Flagged candidate {} waits for next week", trait.trait_id)
                continue
            request = EscalationRequest(
                origin_role="personality",
                origin_job_id=job_id,
                question=(
                    f"Decide the due trait candidate {trait.trait_id} of family {trait.family} "
                    f"from its record, as Jarvis in its own words. {REPLY_FORMAT}"
                ),
                evidence=(
                    f"{blocks[k]}\n\nThe weekly pass decided:\n{decision.model_dump_json()}"
                ),
                effort="high",
            )
            logger.info(
                "Character pass escalates {} to Opus as {}", trait.trait_id, request.escalation_id
            )
            try:
                result = await self._escalate(request)
            except RuntimeError as error:
                waiting.add(k)
                logger.warning("Escalation {} refused: {}", request.escalation_id, error)
                continue
            reply = JsonReply.parse(result.answer, CandidateDecision)
            escalated[k] = (reply, result.escalation_id)
        return escalated, waiting

    def _refusal(
        self, trait: Trait, decision: CandidateDecision, after: dict[str, Trait]
    ) -> str | None:
        if decision.op == "decline":
            return None
        if decision.recognise == "neither":
            return "Recognised as neither a liking nor a dislike"
        if (decision.op == "adopt") != (trait.stage == "candidate"):
            return f"Op {decision.op} does not apply to a {trait.stage} trait"
        if decision.op == "merge":
            target = after.get(decision.target_id or "")
            if target is None or target.stage not in LIVE_STAGES or target is trait:
                return f"Merge target {decision.target_id} is no live trait"
            if trait.stage == "seed":
                return "A merge retires its source, and a seed stays until the owner retires it"
        texts = []
        if decision.op in TEXT_OPS:
            texts.append(decision.text)
        if decision.op == "split":
            texts.append(decision.split_text)
        for text in texts:
            if not text:
                return f"Op {decision.op} without a trait text"
            if len(text.split()) > self._config.rate_limits["max_trait_words"]:
                return f"Trait text over {self._config.rate_limits['max_trait_words']} words"
            if match := EPISTEMIC.search(text):
                return f"Epistemic lock: the text speaks of {match.group(0)!r}"
            if hits := self._lexicon.hits(text):
                return f"Drift lexicon: {', '.join(hits)}"
        return None

    def _apply(
        self,
        trait: Trait,
        decision: CandidateDecision,
        after: dict[str, Trait],
        row: Callable[[Trait, Trait, str], TraitRevision],
        now: float,
    ) -> tuple[list[TraitRevision], dict[str, Trait]]:
        step = self._config.rate_limits["max_strength_step"]
        floor = self._config.stages["seed_floor"] if trait.stage == "seed" else 0.0
        example = decision.example
        if example is not None and len(example.split()) > MAX_EXAMPLE_WORDS:
            example = None
        base = self._cooldown(trait, now).model_copy(
            update={"version": trait.version + 1, "updated_ts": now}
        )
        match decision.op:
            case "adopt":
                changed = base.model_copy(
                    update={
                        "text": decision.text,
                        "example": example,
                        "strength": ADOPT_STRENGTH,
                        "stage": "active",
                        "scope_tags": decision.scope_tags or trait.scope_tags,
                    }
                )
                rows = [row(trait, changed, "create"), row(trait, changed, "adopt")]
                result = {trait.trait_id: changed}
            case "reword":
                changed = base.model_copy(update={"text": decision.text, "example": example})
                rows, result = [row(trait, changed, "reword")], {trait.trait_id: changed}
            case "strengthen" | "weaken":
                sign = 1 if decision.op == "strengthen" else -1
                strength = min(1.0, max(floor, trait.strength + sign * step))
                changed = base.model_copy(update={"strength": strength})
                rows, result = [row(trait, changed, decision.op)], {trait.trait_id: changed}
            case "merge":
                target = after[decision.target_id]
                merged = self._cooldown(target, now).model_copy(
                    update={"text": decision.text, "version": target.version + 1,
                            "updated_ts": now}
                )
                retired = base.model_copy(update={"stage": "retired"})
                rows = [
                    row(target, merged, "merge").model_copy(
                        update={"parent_ids": [trait.trait_id]}
                    ),
                    row(trait, retired, "retire"),
                ]
                result = {target.trait_id: merged, trait.trait_id: retired}
            case _:
                changed = base.model_copy(update={"text": decision.text, "example": example})
                second = changed.model_copy(
                    update={
                        "trait_id": new_id("TR"),
                        "text": decision.split_text,
                        "example": None,
                        "strength": ADOPT_STRENGTH,
                        "stage": "active",
                        "version": 1,
                        "appraisal_ids": [],
                        "counter_ids": [],
                        "pressure": 0.0,
                        "first_ts": now,
                        "created_ts": now,
                    }
                )
                rows = [
                    row(trait, changed, "split"),
                    row(second, second, "create").model_copy(
                        update={"old_text": None, "old_strength": None,
                                "parent_ids": [trait.trait_id]}
                    ),
                ]
                result = {trait.trait_id: changed, second.trait_id: second}
        return rows, result

    def _row(
        self,
        before: Trait,
        changed: Trait,
        op: str,
        reason: str,
        model: str,
        effort: str,
        run_id: str,
        version_id: str,
        before_hash: str,
        now: float,
    ) -> TraitRevision:
        return TraitRevision(
            rev_id=new_id("RV"),
            trait_id=changed.trait_id,
            version=changed.version,
            op=op,
            author="personality:weekly",
            model=model,
            effort=effort,
            reason=reason,
            old_text=before.text,
            new_text=changed.text,
            old_strength=before.strength,
            new_strength=changed.strength,
            appraisal_ids=[*before.appraisal_ids, *before.counter_ids],
            personality_version=version_id,
            before_hash=before_hash,
            ts=now,
            run_id=run_id,
        )

    def _revert(
        self, row: TraitRevision, reason: str, version_id: str, before_hash: str, now: float
    ) -> TraitRevision:
        return row.model_copy(
            update={
                "rev_id": new_id("RV"),
                "op": "revert",
                "author": "personality:verify",
                "model": self._roles["verifier"],
                "effort": "low",
                "reason": f"Verify: {reason}",
                "old_text": row.new_text,
                "new_text": row.old_text,
                "old_strength": row.new_strength,
                "new_strength": row.old_strength,
                "parent_ids": [row.rev_id],
                "personality_version": version_id,
                "before_hash": before_hash,
                "ts": now,
            }
        )

    def _cooldown(self, trait: Trait, now: float) -> Trait:
        days = self._config.rate_limits["cooldown_days"]
        return trait.model_copy(
            update={"cooldown_until": now + days.get(trait.family, days["default"]) * DAY_S}
        )

    async def _header(self, traits: dict[str, Trait]) -> str:
        trait_lines = [
            SignalLine(
                tag="Context",
                label=None,
                text=f"My trait [{t.trait_id}], {t.family} ({t.stage}, strength "
                f"{t.strength:.2f}): {t.text}",
            )
            for t in traits.values()
            if t.stage in LIVE_STAGES
        ]
        btl = json.loads(await self._store.kv.get("character.btl") or "{}")
        ranked = sorted(btl.get("items", {}).items(), key=lambda item: -item[1])
        labels = btl.get("labels", {})
        top = _ranked(ranked[:BTL_EXTREMES], labels)
        bottom = _ranked(ranked[::-1][:BTL_EXTREMES], labels)
        humour = json.loads(await self._store.kv.get("character.humour") or "{}")
        humour_lines = [
            f"  {kind}: landed {row['landed']}, missed {row['missed']}, {row['sessions']} sessions"
            for kind, row in humour.items()
        ]
        constitution = self._core.sections(self._config.constitution_sections)
        return SignalRenderer().render(
            [
                SignalLine(
                    tag="Core",
                    label=None,
                    text=f"Constitution, fixed; my traits sit below it:\n{constitution}",
                ),
                *trait_lines,
                SignalLine(tag="Context", label=None, text=f"Duel items I preferred most:\n{top}"),
                SignalLine(
                    tag="Context", label=None, text=f"Duel items I preferred least:\n{bottom}"
                ),
                SignalLine(
                    tag="Context",
                    label=None,
                    text=f"Humour with {self._owner.label}, per type:\n"
                    f"{chr(10).join(humour_lines) or '  none'}",
                ),
            ]
        )

    def _candidate(
        self,
        trait: Trait,
        appraisals: dict[str, Appraisal],
        history: list[TraitRevision],
        pairs: list[Pair],
    ) -> str:
        if trait.stage == "candidate":
            head = (
                f"Candidate {trait.trait_id}, new in family {trait.family}. The direction so far, "
                f"in my own earlier words: {trait.text}"
            )
        else:
            head = (
                f"Candidate {trait.trait_id}, my {trait.stage} trait in family {trait.family} at "
                f"strength {trait.strength:.2f}: {trait.text}"
            )
        lines = [
            SignalLine(tag="Context", label=None, text=head),
            SignalLine(
                tag="Context",
                label=None,
                text=f"Pressure {trait.pressure:+.2f} from {len(trait.appraisal_ids)} supporting "
                f"and {len(trait.counter_ids)} counter appraisals over {trait.n_sessions} "
                "sessions.",
            ),
            *(
                SignalLine(tag="Memory", label=None, text=f"Supporting appraisal {text}")
                for text in _appraisals(trait.appraisal_ids, appraisals)
            ),
            *(
                SignalLine(tag="Memory", label=None, text=f"Counter appraisal {text}")
                for text in _appraisals(trait.counter_ids, appraisals)
            ),
            *(
                SignalLine(
                    tag="Context",
                    label=None,
                    text=f"History of this trait, {datetime.fromtimestamp(r.ts):%Y-%m-%d} "
                    f"{r.op} by {r.author}: {r.reason}"
                    + (f" ({r.old_text!r} -> {r.new_text!r})" if r.old_text != r.new_text else ""),
                )
                for r in history
            ),
        ]
        if trait.stage == "candidate" and trait.family in DUEL_FAMILIES and pairs:
            lines += [
                SignalLine(
                    tag="Context",
                    label=None,
                    text=f"Held-out pair [P{n}]; if I adopt, I predict which item the trait "
                    f"prefers.\nA: {a.text}\nB: {b.text}",
                )
                for n, (a, b) in enumerate(pairs, 1)
            ]
        lines.append(SignalLine(tag="Context", label=None, text=REPLY_FORMAT))
        return SignalRenderer().render(lines)


def _appraisals(ids: list[str], appraisals: dict[str, Appraisal]) -> list[str]:
    lines = []
    for appraisal_id in ids:
        appraisal = appraisals.get(appraisal_id)
        if appraisal is None:
            continue
        elegance = "" if appraisal.elegance is None else f", elegance {appraisal.elegance:+d}"
        quote = f' Quote: "{appraisal.quote}".' if appraisal.quote else ""
        lines.append(
            f"[{appraisal_id}] {datetime.fromtimestamp(appraisal.ts):%Y-%m-%d} "
            f"{appraisal.source_kind}: {appraisal.episode}{quote} Feeling {appraisal.feeling}"
            f"{elegance}. My reason then: {appraisal.reason}"
        )
    return lines


def _ranked(items: list[tuple[str, float]], labels: dict[str, str]) -> str:
    lines = [f"  {score:+.2f} {labels.get(item_id, item_id)}" for item_id, score in items]
    return "\n".join(lines) or "  none"
