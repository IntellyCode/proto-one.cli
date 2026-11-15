import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import MaintenanceFinished, Memory, MemoryKind, MemoryOp
from jarvis.lessons.candidate_draft import CandidateDraft
from jarvis.lessons.nightly_reply import NightlyReply
from jarvis.lessons.observation_groups import ObservationGroups
from jarvis.lessons.opus_escalation import OpusEscalation
from jarvis.lessons.pass_cost import PassCost
from jarvis.lessons.principle_text import PrincipleText
from jarvis.lessons.promotion_policy import session_key
from jarvis.lessons.rule_attrs import RuleAttrs
from jarvis.lessons.rule_writer import RuleWriter, principle_id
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
RULE_IMPORTANCE = 0.8
CANDIDATE_CONFIDENCE = 0.5
DAY_S = 86_400.0
GROUP_FORMAT = (
    'Reply with one JSON object and nothing else: {"group": "<G-n>", "same_rule": true, '
    '"text": "...", "rule_reason": "...", "reason": "..."}'
)
PRINCIPLE_FORMAT = (
    'Reply with one JSON object and nothing else: {"rule_id": "<id>", "text": "...", '
    '"rule_reason": "..."}'
)
AUTHOR = "consolidator:nightly"


class LessonsNightlyPass:
    """The nightly lessons pass: recurring observations become candidates and principles get words.

    Loose observations of the last `inferred_window_days`, those listed by no active rule and no
    retired rule, group through `ObservationGroups`, and every principle whose `worded_version`
    trails its `version` waits for its general wording. A retired rule is an archived rule with a
    `retired_reason`, or a forgotten rule. One Sonnet query at effort medium reads both blocks and
    returns a `NightlyReply`; its escalated items go one at a time to Opus. Every new text is
    checked by `SentenceCheck` against the quoted observations of its item, and the unsupported
    ones are dropped. The supported groups become inferred candidates at confidence 0.5, the
    supported principles take their new text at `version + 1`, and `RuleWriter.promote` moves
    every rule the policy promotes, demotes or expires, all in one `pass_scope` transaction.

    Args:
        gateway: The Claude gateway.
        store: The memory store.
        bus: The event bus, which carries `MaintenanceFinished`.
        owner: The owner's name, read at each pass.
        config: The Jarvis configuration.
        writer: The writer every lessons pass shares.
        escalate: The Opus escalation path, or None to leave each flagged item for the next night.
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
        self._writer = writer
        self._opus = OpusEscalation(escalate, "lessons", "nightly", "night")
        self._groups = ObservationGroups(config.lessons)
        prompts = PromptLibrary(
            config.paths.config_dir / "prompts",
            config.paths.data_dir / "run",
            owner,
            config.listen.name,
        )
        self._checker = SentenceCheck(gateway, prompts, config.sleep.check_budget_usd)
        self._nightly = OneShot(
            gateway,
            "lessons",
            lambda: prompts.file("lessons_nightly"),
            (config.paths.data_dir / "run" / "lessons").resolve(),
            config.lessons.nightly_budget_usd,
            "medium",
        )
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)

    async def run(self) -> None:
        """Runs the nightly pass."""
        if not await self._gateway.allows("lessons", "verifier"):
            logger.info("Nightly lessons pass held by the budget")
            return
        now = time.time()
        job_id = f"lessons-nightly-{datetime.now(self._zone).date().isoformat()}"
        memories = await self._store.memories.by_kind(KINDS)
        rules = [
            memory for memory in memories if RuleAttrs.of(memory).stage != "observation"
        ]
        observations = [
            memory for memory in memories if RuleAttrs.of(memory).stage == "observation"
        ]
        retired = [
            memory
            for memory in await self._store.memories.by_kind(KINDS, status="archived")
            if (archived := RuleAttrs.of(memory)).stage != "observation"
            and (archived.retired_reason is not None or archived.forgotten is not None)
        ]
        covered = {
            observation_id
            for rule in [*rules, *retired]
            for observation_id in RuleAttrs.of(rule).observation_ids
        }
        window_start = now - self._config.lessons.inferred_window_days * DAY_S
        loose = [
            observation
            for observation in observations
            if observation.created_ts >= window_start and observation.id not in covered
        ]
        groups = []
        if loose:
            vectors = await self._store.embedder.documents(
                [observation.text for observation in loose]
            )
            groups = self._groups.groups(loose, vectors)
        groups_by_id = {
            f"G-{index}": group for index, group in enumerate(groups, start=1)
        }
        principles = [
            rule
            for rule in rules
            if (rule_attrs := RuleAttrs.of(rule)).stage == "principle"
            and rule_attrs.worded_version != rule_attrs.version
        ]
        principles_by_id = {rule.id: rule for rule in principles}
        by_id = {observation.id: observation for observation in observations}
        candidates: dict[str, CandidateDraft] = {}
        wordings: dict[str, PrincipleText] = {}
        escalated = 0
        cost = PassCost()
        if groups or principles:
            group_blocks = {
                group_id: _group_block(group_id, group, self._zone)
                for group_id, group in groups_by_id.items()
            }
            principle_blocks = {
                rule.id: _principle_block(rule, by_id, self._zone)
                for rule in principles
            }
            message = (
                "Groups:\n"
                + ("\n\n".join(group_blocks.values()) or "none")
                + "\n\nPrinciples to word:\n"
                + ("\n\n".join(principle_blocks.values()) or "none")
            )
            text, result = await self._nightly.text(message, job_id)
            cost.add(result.cost_usd)
            try:
                reply = JsonReply.parse(text, NightlyReply)
            except ValueError as error:
                logger.warning("Lessons nightly reply did not parse: {}", error)
                return
            candidates = {
                draft.group: draft
                for draft in reply.candidates
                if draft.group in groups_by_id
            }
            wordings = {
                wording.rule_id: wording
                for wording in reply.principles
                if wording.rule_id in principles_by_id
            }
            for item in reply.escalate:
                candidates.pop(item.item, None)
                wordings.pop(item.item, None)
            for item in reply.escalate:
                if item.item in group_blocks:
                    block, format_line = group_blocks[item.item], GROUP_FORMAT
                elif item.item in principle_blocks:
                    block, format_line = principle_blocks[item.item], PRINCIPLE_FORMAT
                else:
                    logger.warning("Lessons nightly escalates an unknown item {}", item.item)
                    continue
                escalated += 1
                answer, answer_cost, stop = await self._opus.ask(
                    item, block, format_line, job_id
                )
                cost.add(answer_cost)
                if stop:
                    break
                if answer is None:
                    continue
                try:
                    if item.item in group_blocks:
                        candidates[item.item] = JsonReply.parse(answer, CandidateDraft)
                    else:
                        wordings[item.item] = JsonReply.parse(answer, PrincipleText)
                except ValueError as error:
                    logger.warning(
                        "Escalation answer for {} did not parse: {}", item.item, error
                    )
        verification_rule = (
            f"A rule is supported when the quoted words of {self._owner.label} state it or "
            "imply it for the situations it names."
        )
        created: list[tuple[CandidateDraft, list[Memory], dict[str, Any]]] = []
        for group_id, draft in candidates.items():
            if not draft.same_rule or not draft.text:
                continue
            evidence = groups_by_id[group_id]
            if await self._supported(draft.text, evidence, verification_rule, job_id):
                created.append((draft, evidence, _candidate_attrs(draft, evidence)))
            else:
                logger.info("Lessons nightly drops unsupported {}", group_id)
        worded: list[tuple[Memory, PrincipleText, RuleAttrs]] = []
        for rule_id, wording in wordings.items():
            rule = principles_by_id[rule_id]
            evidence = [
                by_id[observation_id]
                for observation_id in RuleAttrs.of(rule).observation_ids
                if observation_id in by_id
                and RuleAttrs.of(by_id[observation_id]).relation in (None, "supports")
            ]
            if not await self._supported(wording.text, evidence, verification_rule, job_id):
                logger.info("Lessons nightly drops unsupported {}", rule_id)
                continue
            version = RuleAttrs.of(rule).version + 1
            worded.append(
                (
                    rule,
                    wording,
                    RuleAttrs(
                        version=version,
                        worded_version=version,
                        rule_reason=wording.rule_reason,
                        principle_id=principle_id(rule),
                    ),
                )
            )
        async with self._store.pass_scope(None, None) as scope:
            add_ops = [
                MemoryOp(
                    op="add",
                    kind=evidence[0].kind,
                    target_id=None,
                    text=draft.text,
                    attrs=attrs,
                    importance=RULE_IMPORTANCE,
                    confidence=CANDIDATE_CONFIDENCE,
                    source_turn_ids=_turns(evidence),
                    scope=None,
                )
                for draft, evidence, attrs in created
            ]
            update_ops = [
                MemoryOp(
                    op="update",
                    kind=rule.kind,
                    target_id=rule.id,
                    text=wording.text,
                    attrs=attrs.stored(),
                    importance=None,
                    confidence=None,
                    scope=None,
                )
                for rule, wording, attrs in worded
            ]
            ids = await scope.apply(add_ops + update_ops, "lessons", job_id)
            for (draft, evidence, attrs), memory_id in zip(
                created, ids[: len(add_ops)], strict=True
            ):
                await self._writer.revise(
                    scope,
                    memory_id,
                    "create",
                    1,
                    draft.reason,
                    None,
                    draft.text,
                    attrs,
                    [observation.id for observation in evidence],
                    now,
                    job_id,
                    author=AUTHOR,
                    effort="medium",
                )
            for rule, wording, attrs in worded:
                await self._writer.revise(
                    scope,
                    principle_id(rule),
                    "reword",
                    attrs.version,
                    wording.rule_reason,
                    rule,
                    wording.text,
                    {**rule.attrs, **attrs.stored()},
                    RuleAttrs.of(rule).observation_ids,
                    now,
                    job_id,
                    author=AUTHOR,
                    effort="medium",
                )
            changes = await self._writer.promote(
                scope, job_id, now, author=AUTHOR, effort="medium"
            )
        logger.info(
            "Lessons nightly: {} groups, {} candidates, {} worded, {} stage changes, {} escalated",
            len(groups),
            len(created),
            len(worded),
            changes,
            escalated,
        )
        self._bus.publish(
            MaintenanceFinished(
                ts=time.time(),
                role="lessons",
                job_id=job_id,
                summary=(
                    f"Grouped loose observations into {len(groups)} groups, drafted "
                    f"{len(created)} candidate lessons, worded {len(worded)} principles, made "
                    f"{changes} stage changes and escalated {escalated}."
                ),
                cost_usd=cost.total,
            )
        )

    async def _supported(
        self, text: str, evidence: list[Memory], rule: str, job_id: str
    ) -> bool:
        """Returns whether the quoted words of `evidence` support `text`."""
        context = "\n".join(
            _observation_line(observation, self._zone) for observation in evidence
        )
        [verdict] = await self._checker.check([text], context, rule, job_id)
        return verdict.supported


def _group_block(group_id: str, group: list[Memory], zone: ZoneInfo | None) -> str:
    return f"[{group_id}]\n" + "\n".join(
        _observation_line(observation, zone) for observation in group
    )


def _principle_block(rule: Memory, by_id: dict[str, Memory], zone: ZoneInfo | None) -> str:
    attrs = RuleAttrs.of(rule)
    support = [
        by_id[observation_id]
        for observation_id in attrs.observation_ids
        if observation_id in by_id
        and RuleAttrs.of(by_id[observation_id]).relation in (None, "supports")
    ]
    block = (
        f'[{rule.id}] {rule.kind} | about {attrs.about_text} | '
        f'scope {attrs.scope_text} | "{rule.text}"'
    )
    lines = [_observation_line(observation, zone) for observation in support]
    return "\n".join([block, *lines]) if lines else block


def _observation_line(observation: Memory, zone: ZoneInfo | None) -> str:
    attrs = RuleAttrs.of(observation)
    date = datetime.fromtimestamp(observation.created_ts, zone).date().isoformat()
    line = (
        f'{observation.id} | {observation.kind} | {attrs.polarity} | '
        f'about {attrs.about_text} | scope {attrs.scope_text} | {date} | '
        f'"{observation.attrs.get("quote", observation.text)}"'
    )
    wrong = attrs.what_went_wrong
    if observation.kind == "lesson" and wrong:
        line += f"\nwhat went wrong: {wrong}"
    return line


def _turns(evidence: list[Memory]) -> list[str]:
    return list(
        dict.fromkeys(
            turn_id
            for observation in evidence
            if (turn_id := RuleAttrs.of(observation).turn_id)
        )
    )


def _candidate_attrs(draft: CandidateDraft, evidence: list[Memory]) -> dict[str, Any]:
    first = evidence[0]
    attrs = RuleAttrs.of(first)
    observed = [RuleAttrs.of(observation) for observation in evidence]
    return RuleAttrs(
        stage="candidate",
        explicit=False,
        about=attrs.about,
        scope_tags=list(attrs.scope_tags or []),
        version=1,
        quote=first.attrs.get("quote", first.text),
        turn_id=attrs.turn_id,
        polarity=attrs.polarity,
        what_went_wrong=attrs.what_went_wrong,
        error_class=attrs.error_class,
        rule_reason=draft.rule_reason,
        examples=[],
        observation_ids=[observation.id for observation in evidence],
        explicit_support=sum(1 for observation in observed if observation.explicit),
        inferred_support=sum(1 for observation in observed if not observation.explicit),
        n_sessions=len({session_key(observation) for observation in evidence}),
        first_seen_ts=min(observation.created_ts for observation in evidence),
        last_support_ts=max(observation.created_ts for observation in evidence),
        times_applied=0,
        times_violated=0,
        last_violated_ts=None,
        helpful=0,
        harmful=0,
        contradictions_open=0,
        retired_reason=None,
    ).stored()
