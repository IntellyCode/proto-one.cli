import json
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import MaintenanceFinished, Memory, MemoryKind
from jarvis.lessons.opus_escalation import OpusEscalation
from jarvis.lessons.pass_cost import PassCost
from jarvis.lessons.rule_attrs import RuleAttrs
from jarvis.lessons.rule_decision import RuleDecision
from jarvis.lessons.rule_decision_writer import RuleDecisionWriter
from jarvis.lessons.rule_writer import RuleWriter, principle_id
from jarvis.lessons.weekly_reply import WeeklyReply
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.one_shot import OneShot
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

KINDS: list[MemoryKind] = ["preference", "lesson"]
VIOLATIONS_KEY = "lessons.weekly_violations"
DAY_S = 86_400.0
WEEKLY_FORMAT = (
    'Reply with one JSON object and nothing else: {"op": "...", "rule_ids": ["<id>"], '
    '"texts": [], "examples": [], "retired_reason": null, "observation_ids": [], '
    '"reason": "..."}'
)


class LessonsWeeklyPass:
    """The weekly lessons review: reword, add examples, merge, split and retire rules from evidence.

    The active candidates and principles arrive with their evidence and two code flags:
    `violated recently` when the rule's violations within `violation_window_days` plus half of
    each self-detected violation since the last review reach `violation_weight`, and
    `close to <id>` when two rules of one kind and polarity meet `merge_cosine`. One Sonnet query
    at effort medium reads the blocks and returns a `WeeklyReply`; its escalated rules go one at a
    time to Opus. Code validates the structure of each decision and `SentenceCheck` checks every
    new text and example against the cited observations' quotes. A rule named by an earlier
    accepted decision, or escalated, takes no further decision of the reply. Every rule the pass
    writes carries `worded_version` equal to its new `version`, so the nightly leaves it as it is
    until its next promotion. The accepted decisions, their revisions and the violation counts of
    the next review commit in one `pass_scope` transaction.

    Args:
        gateway: The Claude gateway.
        store: The memory store.
        bus: The event bus, which carries `MaintenanceFinished`.
        owner: The owner's name, read at each pass.
        config: The Jarvis configuration.
        writer: The writer every lessons pass shares.
        escalate: The Opus escalation path, or None to leave each flagged item for the next week.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: MemoryStore,
        bus: EventBus,
        owner: OwnerName,
        config: JarvisConfig,
        writer: RuleWriter,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]] | None,
    ) -> None:
        self._gateway = gateway
        self._store = store
        self._bus = bus
        self._owner = owner
        self._config = config
        self._decisions = RuleDecisionWriter(writer)
        self._opus = OpusEscalation(escalate, "lessons", "weekly", "week")
        prompts = PromptLibrary(
            config.paths.config_dir / "prompts",
            config.paths.data_dir / "run",
            owner,
            config.listen.name,
        )
        self._checker = SentenceCheck(gateway, prompts, config.sleep.check_budget_usd)
        self._weekly = OneShot(
            gateway,
            "lessons",
            lambda: prompts.file("lessons_weekly"),
            (config.paths.data_dir / "run" / "lessons").resolve(),
            config.lessons.weekly_budget_usd,
            "medium",
        )
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)

    async def run(self) -> None:
        """Runs the weekly review."""
        if not await self._gateway.allows("lessons", "verifier"):
            logger.info("Weekly lessons review held by the budget")
            return
        now = time.time()
        job_id = f"lessons-weekly-{datetime.now(self._zone).date().isoformat()}"
        memories = await self._store.memories.by_kind(KINDS)
        rules = [
            memory for memory in memories if RuleAttrs.of(memory).stage != "observation"
        ]
        observations = [
            memory for memory in memories if RuleAttrs.of(memory).stage == "observation"
        ]
        by_id = {observation.id: observation for observation in observations}
        if not rules:
            self._finish(job_id, 0, 0, 0, 0, None)
            return
        rules_by_id = {rule.id: rule for rule in rules}
        vectors = await self._store.embedder.documents([rule.text for rule in rules])
        close = _close_pairs(rules, vectors, self._config.lessons.merge_cosine)
        stored = json.loads(await self._store.kv.get(VIOLATIONS_KEY) or "{}")
        flags = {
            rule.id: [
                *(
                    ["violated recently"]
                    if _violation_weight(
                        rule,
                        [by_id[i] for i in RuleAttrs.of(rule).observation_ids if i in by_id],
                        stored.get(principle_id(rule), 0),
                        now,
                        self._config.lessons,
                    )
                    >= self._config.lessons.violation_weight
                    else []
                ),
                *[
                    f"close to {other.id}"
                    for other in rules
                    if other.id != rule.id and frozenset((rule.id, other.id)) in close
                ],
            ]
            for rule in rules
        }
        blocks = {
            rule.id: _rule_block(
                rule,
                [by_id[i] for i in RuleAttrs.of(rule).observation_ids if i in by_id],
                flags[rule.id],
                self._zone,
            )
            for rule in rules
        }
        message = "Rules:\n" + ("\n\n".join(blocks.values()) or "none")
        text, result = await self._weekly.text(message, job_id)
        cost = PassCost()
        cost.add(result.cost_usd)
        try:
            reply = JsonReply.parse(text, WeeklyReply)
        except ValueError as error:
            logger.warning("Lessons weekly reply did not parse: {}", error)
            return
        escalated_ids = {item.item for item in reply.escalate}
        decisions = [
            decision
            for decision in reply.decisions
            if not escalated_ids.intersection(decision.rule_ids)
        ]
        escalated = 0
        for item in reply.escalate:
            if item.item not in blocks:
                logger.warning("Lessons weekly escalates an unknown rule {}", item.item)
                continue
            escalated += 1
            answer, answer_cost, stop = await self._opus.ask(
                item, blocks[item.item], WEEKLY_FORMAT, job_id
            )
            cost.add(answer_cost)
            if stop:
                break
            if answer is None:
                continue
            try:
                decisions.append(JsonReply.parse(answer, RuleDecision))
            except ValueError as error:
                logger.warning("Escalation answer for {} did not parse: {}", item.item, error)
        verification_rule = (
            f"A rule is supported when the quoted words of {self._owner.label} state it or "
            "imply it for the situations it names."
        )
        accepted: list[RuleDecision] = []
        decided: set[str] = set()
        refused = dropped = 0
        for decision in decisions:
            problem = _refused(decision, rules_by_id, by_id, close, decided)
            if problem is not None:
                refused += 1
                logger.info(
                    "Lessons weekly refuses {} on {}: {}",
                    decision.op,
                    ", ".join(decision.rule_ids),
                    problem,
                )
                continue
            if not await self._supported(decision, by_id, verification_rule, job_id):
                dropped += 1
                logger.info(
                    "Lessons weekly drops unsupported {}", ", ".join(decision.rule_ids)
                )
                continue
            accepted.append(decision)
            decided.update(decision.rule_ids)
        counts = {principle_id(rule): RuleAttrs.of(rule).times_violated for rule in rules}
        async with self._store.pass_scope(
            None, None, kv={VIOLATIONS_KEY: json.dumps(counts)}
        ) as scope:
            for decision in accepted:
                await self._decisions.write(scope, decision, rules_by_id, now, job_id)
        self._finish(job_id, len(accepted), refused, dropped, escalated, cost.total)

    async def _supported(
        self,
        decision: RuleDecision,
        by_id: dict[str, Memory],
        rule: str,
        job_id: str,
    ) -> bool:
        """Returns whether the cited quotes support every new text and example of `decision`."""
        texts = [*decision.texts, *decision.examples]
        if not texts:
            return True
        context = "\n".join(
            _observation_line(by_id[observation_id], self._zone)
            for observation_id in decision.observation_ids
            if observation_id in by_id
        )
        verdicts = await self._checker.check(texts, context, rule, job_id)
        return all(verdict.supported for verdict in verdicts)

    def _finish(
        self,
        job_id: str,
        applied: int,
        refused: int,
        dropped: int,
        escalated: int,
        cost: float | None,
    ) -> None:
        """Logs the pass's counts and publishes `MaintenanceFinished`."""
        logger.info(
            "Lessons weekly: {} decisions applied, {} refused, {} dropped, {} escalated",
            applied,
            refused,
            dropped,
            escalated,
        )
        self._bus.publish(
            MaintenanceFinished(
                ts=time.time(),
                role="lessons",
                job_id=job_id,
                summary=(
                    f"Applied {applied} lesson decisions, refused {refused}, dropped "
                    f"{dropped} and escalated {escalated}."
                ),
                cost_usd=cost,
            )
        )


def _close_pairs(
    rules: list[Memory], vectors: np.ndarray, cosine: float
) -> set[frozenset[str]]:
    close = set()
    polarities = [RuleAttrs.of(rule).polarity for rule in rules]
    for left in range(len(rules)):
        for right in range(left + 1, len(rules)):
            if (
                rules[left].kind == rules[right].kind
                and polarities[left] == polarities[right]
                and float(vectors[left] @ vectors[right]) >= cosine
            ):
                close.add(frozenset((rules[left].id, rules[right].id)))
    return close


def _violation_weight(
    rule: Memory,
    evidence: list[Memory],
    stored_count: int,
    now: float,
    config: LessonsConfig,
) -> float:
    window_start = now - config.violation_window_days * DAY_S
    recent = sum(
        1
        for observation in evidence
        if RuleAttrs.of(observation).relation == "violates"
        and observation.created_ts >= window_start
    )
    return recent + 0.5 * max(0, RuleAttrs.of(rule).times_violated - stored_count)


def _refused(
    decision: RuleDecision,
    rules_by_id: dict[str, Memory],
    by_id: dict[str, Memory],
    close: set[frozenset[str]],
    decided: set[str],
) -> str | None:
    ids = decision.rule_ids
    if not ids or any(rule_id not in rules_by_id for rule_id in ids):
        return "a rule is absent"
    if len(set(ids)) != len(ids):
        return "a rule is named twice"
    if decided.intersection(ids):
        return "a rule is decided twice"
    if decision.op == "reword":
        if len(ids) != 1 or len(decision.texts) != 1:
            return "reword takes one rule and one text"
    elif decision.op == "add_example":
        if len(ids) != 1 or not decision.examples:
            return "add_example takes one rule and examples"
    elif decision.op == "merge":
        if len(ids) < 2 or len(decision.texts) != 1:
            return "merge takes two rules and one text"
        for left in range(len(ids)):
            for right in range(left + 1, len(ids)):
                if frozenset((ids[left], ids[right])) not in close:
                    return "the rules are not flagged close"
    elif decision.op == "split":
        if len(ids) != 1 or len(decision.texts) < 2:
            return "split takes one rule and two texts"
    elif decision.op == "retire":
        if len(ids) != 1 or decision.retired_reason is None:
            return "retire takes one rule and a reason"
    if decision.op != "add_example":
        for rule in (rules_by_id[rule_id] for rule_id in ids):
            if RuleAttrs.of(rule).explicit_support >= 1 and not _cites_explicit(
                rule, decision, by_id
            ):
                return "an explicit rule changes with an explicit observation"
    return None


def _cites_explicit(
    rule: Memory, decision: RuleDecision, by_id: dict[str, Memory]
) -> bool:
    return any(
        observation_id in decision.observation_ids
        and observation_id in by_id
        and RuleAttrs.of(by_id[observation_id]).explicit
        for observation_id in RuleAttrs.of(rule).observation_ids
    )


def _rule_block(
    rule: Memory, evidence: list[Memory], flags: list[str], zone: ZoneInfo | None
) -> str:
    attrs = RuleAttrs.of(rule)
    lines = [
        f'[{rule.id}] {rule.kind} | {attrs.stage} | explicit {_flag(attrs.explicit)} '
        f'| about {attrs.about_text} | scope {attrs.scope_text} | confidence {rule.confidence} | '
        f'applied {attrs.times_applied} | violated {attrs.times_violated} '
        f'| helpful {attrs.helpful} | harmful {attrs.harmful} | '
        f'"{rule.text}"'
    ]
    if flags:
        lines.append("flags: " + ", ".join(flags))
    examples = attrs.examples or []
    if examples:
        lines.append("examples: " + " | ".join(f'"{example}"' for example in examples))
    lines += [_observation_line(observation, zone) for observation in evidence]
    return "\n".join(lines)


def _observation_line(observation: Memory, zone: ZoneInfo | None) -> str:
    attrs = RuleAttrs.of(observation)
    date = datetime.fromtimestamp(observation.created_ts, zone).date().isoformat()
    relation = attrs.relation or "none"
    return (
        f'{observation.id} | {relation} | explicit {_flag(attrs.explicit)} | '
        f'{date} | "{observation.attrs.get("quote", observation.text)}"'
    )


def _flag(value: Any) -> str:
    return "true" if value else "false"
