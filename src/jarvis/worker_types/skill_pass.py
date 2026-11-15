import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.worker_types_config import WorkerTypesConfig
from jarvis.contracts import Effort, MaintenanceFinished
from jarvis.lessons.opus_escalation import OpusEscalation
from jarvis.lessons.pass_cost import PassCost
from jarvis.lessons.rule_escalation import RuleEscalation
from jarvis.memory.kv_store import KvStore
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.one_shot import OneShot
from jarvis.worker_types.draft_check import DraftCheck
from jarvis.worker_types.new_type import NewType
from jarvis.worker_types.prompt_value import quoted
from jarvis.worker_types.skill_reply import SkillReply
from jarvis.worker_types.skill_verify import SkillVerify
from jarvis.worker_types.task_case import TaskCase
from jarvis.worker_types.task_evidence import TaskEvidence
from jarvis.worker_types.type_revision import TypeRevision
from jarvis.worker_types.worker_type import WorkerType
from jarvis.worker_types.worker_type_store import CUT, WorkerTypeStore
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

LAST_KEY = "worker_types.last_pass_ts"
DAY_S = 86_400.0
EFFORT: Effort = "medium"
NEW_FORMAT = (
    'Reply with one JSON object and nothing else: {"name": "...", "when": "...", "skill": "...", '
    '"tasks": ["K-..."], "reason": "...", "citations": [{"rule": "...", "task": "K-...", "quote": '
    '"..."}]}. The skill text is Markdown with the sections "## The work", "## How the owner '
    'wants it done", "## Steps that repeat" and "## Learned from corrections", within the '
    "character limit of the Limits line. Every line of the skill text except a short heading "
    "carries one citation: a task and his quoted words of at least 12 characters, or at least as "
    "many tasks as the Limits line names. A citation holds either `task` and `quote`, or `tasks` "
    "alone. `name` is a slug of lower-case letters, digits and hyphens, at most 40 characters; "
    "`when` is one line of at most 160 characters."
)
REVISION_FORMAT = (
    'Reply with one JSON object and nothing else: {"type": "<slug>", "when": "...", "skill": '
    '"...", "tasks": ["K-..."], "reason": "...", "citations": [{"rule": "...", "task": "K-...", '
    '"quote": "..."}]}. The skill text is the whole revised text, keeping every line the tasks '
    "leave standing, within the character limit of the Limits line. Every line of the skill text "
    "except a short heading carries one citation: a task and his quoted words of at least 12 "
    "characters, or at least as many tasks as the Limits line names. A citation holds either "
    "`task` and `quote`, or `tasks` alone. To remove or reword a line of the current text, "
    "cite that line with `task` and `quote`. `when` is one line of at most 160 characters."
)


def _normal(text: str) -> str:
    """Returns `text` with each line's trailing spaces stripped and its blank lines left out."""
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip())


class SkillPass:
    """The nightly skill pass: worker types drawn from repeating tasks and revised from corrections.

    One Sonnet query at effort medium reads the types and the tasks of the last `window_days`
    days and returns a `SkillReply`; each escalated item goes to Opus in turn. `DraftCheck`
    admits each draft, `SkillVerify` keeps the lines of its text whose citations stand, and the
    store writes up to `max_new` new types and `max_revisions` revisions. The pass queries the
    model only when a task finished since the previous pass, holds while the `skills` role is
    over its daily budget, stamps its time in `kv` under `LAST_KEY` once its writes are done, and
    publishes `MaintenanceFinished`. A revision whose text matches the current one, trailing
    spaces and blank lines aside, leaves the file as it stands. Every text the pass sends to a
    model goes through `quoted`.

    Args:
        gateway: The Claude gateway.
        store: The worker type folders.
        evidence: The finished tasks the pass reads, and the blocks it reads them in.
        verify: The citation check each draft meets before it is written.
        kv: The key-value store holding the last pass time.
        bus: The event bus, which carries `MaintenanceFinished`.
        config: The skill pass's window, thresholds and guards.
        prompt: Returns the absolute path of the pass's system prompt file.
        run_dir: The folder the pass's session runs in.
        escalate: The Opus escalation path, or None to skip each flagged item.
        zone: The local time zone, or None for the system zone.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: WorkerTypeStore,
        evidence: TaskEvidence,
        verify: SkillVerify,
        kv: KvStore,
        bus: EventBus,
        config: WorkerTypesConfig,
        prompt: Callable[[], Path],
        run_dir: Path,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]] | None,
        zone: ZoneInfo | None,
    ):
        self._gateway = gateway
        self._store = store
        self._evidence = evidence
        self._verify = verify
        self._kv = kv
        self._bus = bus
        self._config = config
        self._zone = zone
        self._ask = OneShot(
            gateway,
            "skills",
            prompt,
            (run_dir / "skills").resolve(),
            config.budget_usd,
            EFFORT,
        )
        self._opus = OpusEscalation(escalate, "skills", "skill pass", "night")
        self._check = DraftCheck(config)

    async def run(self):
        """Runs the skill pass."""
        if not await self._gateway.allows("skills", "verifier"):
            logger.info("Skill pass held by the budget")
            return
        now = time.time()
        last = await self._kv.get(LAST_KEY)
        kinds = await asyncio.to_thread(self._store.all)
        cases = await self._evidence.cases(now - self._config.window_days * DAY_S, kinds)
        if last is not None and not any(
            case.record.finished_ts is not None and case.record.finished_ts > float(last)
            for case in cases
        ):
            logger.info("Skill pass: no task finished since the last pass")
            return
        if not cases:
            await self._kv.set(LAST_KEY, str(now))
            logger.info("Skill pass: no finished task in the window")
            return
        job_id = f"skills-{datetime.now(self._zone).date().isoformat()}"
        text, result = await self._ask.text(self._evidence.message(cases, kinds), job_id)
        cost = PassCost()
        cost.add(result.cost_usd)
        checked_before = self._verify.cost_usd
        try:
            reply = JsonReply.parse(text, SkillReply)
        except ValueError as error:
            logger.warning("Skill pass reply did not parse: {}", error)
            return
        news, revisions, escalated = await self._escalations(reply, cases, kinds, job_id, cost)
        created = revised = 0
        for draft in news:
            if created == self._config.max_new:
                logger.info("Skill pass stops at {} new types", self._config.max_new)
                break
            if await self._create(draft, cases, kinds, now, job_id):
                created += 1
        revised_slugs: set[str] = set()
        for draft in revisions:
            if draft.type in revised_slugs:
                logger.info("Skill pass skips the later revision of {}", draft.type)
                continue
            if revised == self._config.max_revisions:
                logger.info("Skill pass stops at {} revisions", self._config.max_revisions)
                break
            if await self._revise(draft, cases, kinds, now, job_id):
                revised += 1
                revised_slugs.add(draft.type)
        cost.add(self._verify.cost_usd - checked_before)
        summary = (
            f"Read {len(cases)} tasks, wrote {created} new worker types, revised "
            f"{revised} and escalated {escalated}."
        )
        await self._finish(now, job_id, cost, summary)

    async def _escalations(
        self,
        reply: SkillReply,
        cases: list[TaskCase],
        kinds: list[WorkerType],
        job_id: str,
        cost: PassCost,
    ) -> tuple[list[NewType], list[TypeRevision], int]:
        """Returns the drafts with Opus's answers and the answered count."""
        news = list(reply.new)
        revisions = list(reply.revise)
        escalated = 0
        for item in reply.escalate[: self._config.max_escalations]:
            if item.item != "new":
                revisions = [draft for draft in revisions if draft.type != item.item]
            answer, answer_cost, _ = await self._opus.ask(
                RuleEscalation(
                    item=item.item, question=quoted(item.question), reason=quoted(item.reason)
                ),
                self._evidence.focus(item, cases, kinds),
                NEW_FORMAT if item.item == "new" else REVISION_FORMAT,
                job_id,
            )
            cost.add(answer_cost)
            if answer is None:
                logger.info("Skill pass leaves the escalation of {} for the next pass", item.item)
                continue
            try:
                if item.item == "new":
                    news.append(JsonReply.parse(answer, NewType))
                else:
                    revisions.append(JsonReply.parse(answer, TypeRevision))
            except ValueError as error:
                logger.warning(
                    "Skill pass escalation answer for {} did not parse: {}", item.item, error
                )
                continue
            escalated += 1
        return news, revisions, escalated

    async def _create(
        self,
        draft: NewType,
        cases: list[TaskCase],
        kinds: list[WorkerType],
        now: float,
        job_id: str,
    ) -> bool:
        """Checks one new type and writes it; returns whether it wrote."""
        reason, ids = self._check.new(draft, cases, kinds, self._store.exists)
        if reason is not None:
            logger.info("Skill pass drops new type {}: {}", draft.name, reason)
            return False
        slug = draft.name.strip()
        when = draft.when.strip()
        skill = await self._verify.kept(
            slug, draft.skill.strip(), draft.citations, cases, kinds, "", job_id
        )
        if not SkillVerify.lines(skill):
            logger.info("Skill pass drops new type {}: no line of its text stands", slug)
            return False
        kind = await asyncio.to_thread(self._store.create, slug, slug, when, skill, ids, now)
        if kind is None:
            logger.info("Skill pass leaves new type {}: its folder exists", slug)
            return False
        kinds.append(kind)
        return True

    async def _revise(
        self,
        draft: TypeRevision,
        cases: list[TaskCase],
        kinds: list[WorkerType],
        now: float,
        job_id: str,
    ) -> bool:
        """Checks one revision and writes it; returns whether it wrote."""
        reason = self._check.revision(draft, cases, kinds)
        if reason is not None:
            logger.info("Skill pass drops revision of {}: {}", draft.type, reason)
            return False
        kind = next(kind for kind in kinds if kind.slug == draft.type)
        when = (draft.when or kind.when).strip()
        skill = await self._verify.kept(
            kind.slug, draft.skill.strip(), draft.citations, cases, kinds, kind.skill, job_id
        )
        if not SkillVerify.lines(skill):
            logger.info("Skill pass drops revision of {}: no line of its text stands", kind.slug)
            return False
        if when == kind.when.strip() and _normal(skill) == _normal(kind.skill):
            logger.info(
                "Skill pass drops revision of {}: its text equals the current one", kind.slug
            )
            return False
        if len(skill) > self._config.max_skill_chars or kind.skill.endswith(CUT):
            logger.warning(
                "Skill pass drops the revision of {}: the type loads cut or the text passes the "
                "limit of {} characters",
                kind.slug,
                self._config.max_skill_chars,
            )
            return False
        written = await asyncio.to_thread(self._store.revise, kind.slug, when, skill, now)
        return written is not None

    async def _finish(self, now: float, job_id: str, cost: PassCost, summary: str):
        """Stamps the pass and publishes `MaintenanceFinished`."""
        await self._kv.set(LAST_KEY, str(now))
        logger.info("Skill pass: {}", summary)
        self._bus.publish(
            MaintenanceFinished(
                ts=time.time(),
                role="skills",
                job_id=job_id,
                summary=summary,
                cost_usd=cost.total,
            )
        )
