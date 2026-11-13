from collections.abc import Callable

from jarvis.character.candidate_decision import CandidateDecision
from jarvis.config.character_config import CharacterConfig
from jarvis.contracts import Trait, TraitRevision
from jarvis.ids import new_id

ADOPT_STRENGTH = 0.5
DAY_S = 86_400.0


class TraitReviser:
    """Builds the changed traits and revision rows of an applied decision, a revert or a cooldown.

    `apply` builds the traits and rows one decision sets, at `ADOPT_STRENGTH` for a new trait and
    within `max_strength_step` and `seed_floor` for a strength change. `row` builds one revision
    record, `revert` the revision that undoes a row the verifier leaves unsupported and `cooldown`
    the trait with its next eligible time.

    Args:
        config: The character layer's settings.
        roles: The model alias of each role.
    """

    def __init__(self, config: CharacterConfig, roles: dict[str, str]) -> None:
        self._config = config
        self._roles = roles

    def apply(
        self,
        trait: Trait,
        decision: CandidateDecision,
        after: dict[str, Trait],
        row: Callable[[Trait, Trait, str], TraitRevision],
        now: float,
    ) -> tuple[list[TraitRevision], dict[str, Trait]]:
        """Returns the revision rows and the changed traits of `decision` on `trait`."""
        step = self._config.rate_limits["max_strength_step"]
        floor = self._config.stages["seed_floor"] if trait.stage == "seed" else 0.0
        example = decision.example
        base = self.cooldown(trait, now).model_copy(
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
                merged = self.cooldown(target, now).model_copy(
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

    def row(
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
        """Returns the `personality:weekly` revision that records one change."""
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

    def revert(
        self, row: TraitRevision, reason: str, version_id: str, before_hash: str, now: float
    ) -> TraitRevision:
        """Returns the `personality:verify` revision that undoes `row`."""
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

    def cooldown(self, trait: Trait, now: float) -> Trait:
        """Returns `trait` with its next eligible time by family."""
        days = self._config.rate_limits["cooldown_days"]
        return trait.model_copy(
            update={"cooldown_until": now + days.get(trait.family, days["default"]) * DAY_S}
        )
