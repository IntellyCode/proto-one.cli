from typing import Any, Literal

from loguru import logger

from jarvis.contracts import Effort, Memory, MemoryKind, MemoryOp, PrincipleRevision
from jarvis.ids import new_id
from jarvis.lessons.promotion_policy import PromotionPolicy
from jarvis.lessons.rule_attrs import RuleAttrs
from jarvis.memory import MemoryStore
from jarvis.memory.pass_scope import PassScope

KINDS: list[MemoryKind] = ["preference", "lesson"]
EXPIRED = "expired"


class RuleWriter:
    """Writes each lessons pass's stage changes and keeps every rule's revision history.

    `revise` appends one `PrincipleRevision` under a rule's stable id. `promote` reads the active
    candidates and principles, asks `PromotionPolicy` which ones move, applies each update in the
    pass's transaction and appends its revision; an expired candidate is retired and archived.

    Args:
        store: The memory store.
        policy: The code rules that move rules between stages.
        model: The model that writes the pass.
    """

    def __init__(self, store: MemoryStore, policy: PromotionPolicy, model: str) -> None:
        self._store = store
        self._policy = policy
        self._model = model

    async def revise(
        self,
        scope: PassScope,
        principle_id: str,
        op: Literal[
            "create",
            "promote",
            "reword",
            "rescope",
            "add_example",
            "merge",
            "split",
            "demote",
            "retire",
            "restore",
            "revert",
        ],
        version: int,
        reason: str,
        before: Memory | None,
        new_text: str | None,
        new_attrs: dict[str, Any],
        observation_ids: list[str],
        now: float,
        run_id: str,
        *,
        author: str,
        effort: Effort,
        parent_ids: list[str] | None = None,
    ) -> None:
        """Appends one revision of the rule `principle_id` at `version`.

        Args:
            scope: The pass's transaction.
            principle_id: The stable id of the rule.
            op: The kind of change.
            version: The rule's version after the change.
            reason: The evidence and the change in one or two sentences.
            before: The rule's row before the change, or None for a new rule.
            new_text: The rule's text after the change.
            new_attrs: The rule's attributes after the change.
            observation_ids: The observations that justify the change.
            now: The time of the change.
            run_id: The pass that produced the change.
            author: The pass, such as `consolidator:nightly`.
            effort: The effort of the pass's query.
            parent_ids: The rules a merge or a split replaces.
        """
        await scope.append_revision(
            PrincipleRevision(
                rev_id=new_id("R"),
                principle_id=principle_id,
                version=version,
                op=op,
                author=author,
                model=self._model,
                effort=effort,
                reason=reason,
                old_text=None if before is None else before.text,
                new_text=new_text,
                old_attrs=None if before is None else before.attrs,
                new_attrs=new_attrs,
                parent_ids=[] if parent_ids is None else parent_ids,
                observation_ids=observation_ids,
                ts=now,
                run_id=run_id,
            )
        )
        logger.info("Rule {} revision {}: {}", principle_id, version, op)
        logger.debug("Rule {} revision {}: {} ({})", principle_id, version, op, reason)

    async def promote(
        self, scope: PassScope, run_id: str, now: float, *, author: str, effort: Effort
    ) -> int:
        """Moves every rule the policy promotes, demotes or expires, as `author`.

        Returns:
            The number of rules that moved.
        """
        active = await self._store.memories.by_kind(KINDS)
        rules = {
            memory.id: memory
            for memory in active
            if RuleAttrs.of(memory).stage != "observation"
        }
        observations = [
            memory for memory in active if RuleAttrs.of(memory).stage == "observation"
        ]
        changes = self._policy.changes(list(rules.values()), observations, now)
        attrs = [
            RuleAttrs(
                stage=change.stage,
                version=RuleAttrs.of(rules[change.rule_id]).version + 1,
                principle_id=principle_id(rules[change.rule_id]),
                **({"retired_reason": EXPIRED} if change.op == "retire" else {}),
            ).stored()
            for change in changes
        ]
        ops = [
            MemoryOp(
                op="update",
                kind=rules[change.rule_id].kind,
                target_id=change.rule_id,
                text=None,
                attrs=updated,
                importance=None,
                confidence=change.confidence,
                scope=None,
            )
            for change, updated in zip(changes, attrs, strict=True)
        ]
        ids = await scope.apply(ops, "lessons", run_id)
        retiring = [
            (change, memory_id)
            for change, memory_id in zip(changes, ids, strict=True)
            if change.op == "retire"
        ]
        if retiring:
            await scope.apply(
                [
                    MemoryOp(
                        op="archive",
                        kind=rules[change.rule_id].kind,
                        target_id=memory_id,
                        text=None,
                        importance=None,
                        confidence=None,
                        scope=None,
                    )
                    for change, memory_id in retiring
                ],
                "lessons",
                run_id,
            )
        for change, updated in zip(changes, attrs, strict=True):
            rule = rules[change.rule_id]
            await self.revise(
                scope,
                principle_id(rule),
                change.op,
                updated["version"],
                change.reason,
                rule,
                rule.text,
                {**rule.attrs, **updated},
                change.observation_ids,
                now,
                run_id,
                author=author,
                effort=effort,
            )
        return len(changes)


def principle_id(rule: Memory) -> str:
    """Returns the stable id of `rule`: the id of its first row."""
    stable_id = RuleAttrs.of(rule).principle_id
    return rule.id if stable_id is None else stable_id
