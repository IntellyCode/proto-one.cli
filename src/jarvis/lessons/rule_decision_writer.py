from typing import Any

from jarvis.contracts import Memory, MemoryOp
from jarvis.lessons.rule_attrs import RuleAttrs
from jarvis.lessons.rule_decision import RuleDecision
from jarvis.lessons.rule_writer import RuleWriter, principle_id
from jarvis.memory.pass_scope import PassScope

AUTHOR = "consolidator:weekly"


class RuleDecisionWriter:
    """Writes each accepted decision of the weekly review and its revisions in the pass's scope.

    Every rule a decision writes carries `worded_version` equal to its new `version`. A merge adds
    one rule over the parents and archives them as superseded; a split rewords the rule and adds
    one copy per further text; a retire archives the rule with the decision's reason.

    Args:
        writer: The writer every lessons pass shares, which appends the revisions.
    """

    def __init__(self, writer: RuleWriter) -> None:
        self._writer = writer

    async def write(
        self,
        scope: PassScope,
        decision: RuleDecision,
        rules_by_id: dict[str, Memory],
        now: float,
        job_id: str,
    ) -> None:
        """Writes one accepted decision through the method of its `op`.

        Args:
            scope: The pass's transaction.
            decision: The accepted decision.
            rules_by_id: The active rules by id, holding every rule the decision names.
            now: The time of the pass.
            job_id: The pass's job.
        """
        rules = [rules_by_id[rule_id] for rule_id in decision.rule_ids]
        if decision.op in ("reword", "add_example"):
            await self.reword(scope, decision, rules[0], now, job_id)
        elif decision.op == "merge":
            await self.merge(scope, decision, rules, now, job_id)
        elif decision.op == "split":
            await self.split(scope, decision, rules[0], now, job_id)
        elif decision.op == "retire":
            await self.retire(scope, decision, rules[0], now, job_id)

    async def reword(
        self, scope: PassScope, decision: RuleDecision, rule: Memory, now: float, job_id: str
    ) -> None:
        """Writes a reword or an add_example: the rule's new text and examples at `version + 1`."""
        version = RuleAttrs.of(rule).version + 1
        attrs = RuleAttrs(version=version, worded_version=version, principle_id=principle_id(rule))
        if decision.examples:
            attrs.examples = list(decision.examples)
        await scope.apply(
            [
                MemoryOp(
                    op="update",
                    kind=rule.kind,
                    target_id=rule.id,
                    text=decision.texts[0] if decision.texts else None,
                    attrs=attrs.stored(),
                    importance=None,
                    confidence=None,
                    scope=None,
                )
            ],
            "lessons",
            job_id,
        )
        await self._writer.revise(
            scope,
            principle_id(rule),
            decision.op,
            version,
            decision.reason,
            rule,
            decision.texts[0] if decision.texts else rule.text,
            {**rule.attrs, **attrs.stored()},
            decision.observation_ids,
            now,
            job_id,
            author=AUTHOR,
            effort="medium",
        )

    async def merge(
        self,
        scope: PassScope,
        decision: RuleDecision,
        rules: list[Memory],
        now: float,
        job_id: str,
    ) -> None:
        """Writes a merge: one new rule from `rules`, which retire as superseded."""
        first = rules[0]
        attrs = _merged_attrs(rules)
        ids = await scope.apply(
            [
                MemoryOp(
                    op="add",
                    kind=first.kind,
                    target_id=None,
                    text=decision.texts[0],
                    attrs=attrs,
                    importance=max(rule.importance for rule in rules),
                    confidence=max(rule.confidence for rule in rules),
                    source_turn_ids=_union([rule.source_turn_ids for rule in rules]),
                    scope=first.scope,
                ),
                *[
                    MemoryOp(
                        op="update",
                        kind=rule.kind,
                        target_id=rule.id,
                        text=None,
                        attrs=RuleAttrs(
                            retired_reason="superseded",
                            version=RuleAttrs.of(rule).version + 1,
                            principle_id=principle_id(rule),
                        ).stored(),
                        importance=None,
                        confidence=None,
                        scope=None,
                    )
                    for rule in rules
                ],
            ],
            "lessons",
            job_id,
        )
        await scope.apply(
            [
                MemoryOp(
                    op="archive",
                    kind=rule.kind,
                    target_id=memory_id,
                    text=None,
                    importance=None,
                    confidence=None,
                    scope=None,
                )
                for rule, memory_id in zip(rules, ids[1:], strict=True)
            ],
            "lessons",
            job_id,
        )
        await self._writer.revise(
            scope,
            ids[0],
            "merge",
            1,
            decision.reason,
            None,
            decision.texts[0],
            attrs,
            decision.observation_ids,
            now,
            job_id,
            author=AUTHOR,
            effort="medium",
            parent_ids=[principle_id(rule) for rule in rules],
        )
        for rule in rules:
            version = RuleAttrs.of(rule).version + 1
            await self._writer.revise(
                scope,
                principle_id(rule),
                "retire",
                version,
                decision.reason,
                rule,
                rule.text,
                {**rule.attrs, **RuleAttrs(retired_reason="superseded", version=version).stored()},
                decision.observation_ids,
                now,
                job_id,
                author=AUTHOR,
                effort="medium",
            )

    async def split(
        self, scope: PassScope, decision: RuleDecision, rule: Memory, now: float, job_id: str
    ) -> None:
        """Writes a split: the rule takes the first text and each further text adds a copy."""
        version = RuleAttrs.of(rule).version + 1
        copied = [
            {
                **rule.attrs,
                **RuleAttrs(
                    split_from=principle_id(rule),
                    version=1,
                    worded_version=1,
                    retired_reason=None,
                ).stored(),
            }
            for _ in decision.texts[1:]
        ]
        for attrs in copied:
            attrs.pop("principle_id", None)
        reworded = RuleAttrs(
            version=version, worded_version=version, principle_id=principle_id(rule)
        )
        ids = await scope.apply(
            [
                MemoryOp(
                    op="update",
                    kind=rule.kind,
                    target_id=rule.id,
                    text=decision.texts[0],
                    attrs=reworded.stored(),
                    importance=None,
                    confidence=None,
                    scope=None,
                ),
                *[
                    MemoryOp(
                        op="add",
                        kind=rule.kind,
                        target_id=None,
                        text=text,
                        attrs=attrs,
                        importance=rule.importance,
                        confidence=rule.confidence,
                        source_turn_ids=rule.source_turn_ids,
                        scope=rule.scope,
                    )
                    for text, attrs in zip(decision.texts[1:], copied, strict=True)
                ],
            ],
            "lessons",
            job_id,
        )
        await self._writer.revise(
            scope,
            principle_id(rule),
            "split",
            version,
            decision.reason,
            rule,
            decision.texts[0],
            {**rule.attrs, **reworded.stored()},
            decision.observation_ids,
            now,
            job_id,
            author=AUTHOR,
            effort="medium",
            parent_ids=[principle_id(rule)],
        )
        for text, attrs, memory_id in zip(
            decision.texts[1:], copied, ids[1:], strict=True
        ):
            await self._writer.revise(
                scope,
                memory_id,
                "split",
                1,
                decision.reason,
                None,
                text,
                attrs,
                decision.observation_ids,
                now,
                job_id,
                author=AUTHOR,
                effort="medium",
                parent_ids=[principle_id(rule)],
            )

    async def retire(
        self, scope: PassScope, decision: RuleDecision, rule: Memory, now: float, job_id: str
    ) -> None:
        """Writes a retire: the rule takes the decision's `retired_reason` and is archived."""
        version = RuleAttrs.of(rule).version + 1
        attrs = RuleAttrs(
            retired_reason=decision.retired_reason,
            version=version,
            principle_id=principle_id(rule),
        ).stored()
        ids = await scope.apply(
            [
                MemoryOp(
                    op="update",
                    kind=rule.kind,
                    target_id=rule.id,
                    text=None,
                    attrs=attrs,
                    importance=None,
                    confidence=None,
                    scope=None,
                )
            ],
            "lessons",
            job_id,
        )
        await scope.apply(
            [
                MemoryOp(
                    op="archive",
                    kind=rule.kind,
                    target_id=ids[0],
                    text=None,
                    importance=None,
                    confidence=None,
                    scope=None,
                )
            ],
            "lessons",
            job_id,
        )
        await self._writer.revise(
            scope,
            principle_id(rule),
            "retire",
            version,
            decision.reason,
            rule,
            rule.text,
            {**rule.attrs, **attrs},
            decision.observation_ids,
            now,
            job_id,
            author=AUTHOR,
            effort="medium",
        )


def _merged_attrs(rules: list[Memory]) -> dict[str, Any]:
    each = [RuleAttrs.of(rule) for rule in rules]
    attrs = {**rules[0].attrs}
    attrs.pop("principle_id", None)
    attrs.update(
        RuleAttrs(
            stage=(
                "principle"
                if any(rule.stage == "principle" for rule in each)
                else "candidate"
            ),
            explicit=any(rule.explicit for rule in each),
            observation_ids=_union([rule.observation_ids for rule in each]),
            explicit_support=sum(rule.explicit_support for rule in each),
            inferred_support=sum(rule.inferred_support for rule in each),
            n_sessions=sum(rule.n_sessions for rule in each),
            times_applied=sum(rule.times_applied for rule in each),
            times_violated=sum(rule.times_violated for rule in each),
            last_violated_ts=max(
                (rule.last_violated_ts for rule in each if rule.last_violated_ts is not None),
                default=None,
            ),
            helpful=sum(rule.helpful for rule in each),
            harmful=sum(rule.harmful for rule in each),
            contradictions_open=sum(rule.contradictions_open for rule in each),
            first_seen_ts=min(
                rule.attrs.get("first_seen_ts", rule.created_ts) for rule in rules
            ),
            last_support_ts=max(
                rule.attrs.get("last_support_ts", rule.created_ts) for rule in rules
            ),
            version=1,
            worded_version=1,
            retired_reason=None,
        ).stored()
    )
    return attrs


def _union(groups: list[list[str]]) -> list[str]:
    return list(dict.fromkeys(item for group in groups for item in group))
