import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import Appraisal, Prediction, PredictionDraft, WikiPage
from jarvis.contracts.events.conversation_ended import ConversationEnded
from jarvis.contracts.events.conversation_started import ConversationStarted
from jarvis.contracts.events.heartbeat_ticked import HeartbeatTicked
from jarvis.contracts.ports.face_source_port import FaceSourcePort
from jarvis.contracts.ports.proposal_port import ProposalPort
from jarvis.contracts.records.appraisal import SALIENCE_FACTOR
from jarvis.contracts.records.heartbeat_record import HeartbeatRecord
from jarvis.contracts.records.injection import Injection
from jarvis.contracts.records.signal_line import SignalLine
from jarvis.contracts.records.speech_proposal import SpeechProposal
from jarvis.heartbeat.admission_policy import AdmissionPolicy
from jarvis.heartbeat.curiosity import Curiosity
from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome
from jarvis.heartbeat.read_start import ReadStart
from jarvis.heartbeat.wiki_read import WikiRead
from jarvis.heartbeat.wiki_read_tick import WikiReadTick
from jarvis.ids import new_id
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.personality_store import PersonalityStore
from jarvis.memory.turn_log import TurnLog
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.signals.signal_renderer import SignalRenderer

POLL_S = 60.0
MAX_BACKOFF = 4
PROPOSAL_TTL_S = 600.0
CHALLENGE_BONUS = 2
MODEL = "sonnet"


class Heartbeat:
    """Idle curiosity: read ticks under code-only admission.

    The schedule checks admission at least every `POLL_S` seconds of wall-clock time, so any
    stretch of missed ticks, after sleep or a pause, yields one tick. An attempt that ends before
    the model call, because admission rejects it or no page is due, leaves the cadence untouched.
    A quiet outcome doubles the interval up to `MAX_BACKOFF` times, and `ConversationEnded`
    resets it. Each tick runs up to `parallel` reads at once, each in its own session, starting
    where `Curiosity` says: empty for a read whose model chooses, or at a steer's page. A steered
    read's outcome goes back to its steer with the page read.

    Each tick stores its prediction through `PersonalityStore`, then the grade when its quote
    occurs in the page text, and at most one appraisal with source `heartbeat_read` and weight
    `source_weight` times the salience factor (0.5, 1.0, 1.5 for salience 1 to 3). The grade's
    `prediction_id` takes the stored prediction's id, and an appraisal with salience outside
    1..3 stays unstored. It writes one `heartbeat_log` row with its gist draft and the
    prediction and appraisal ids, and publishes `HeartbeatTicked`; a tick whose read fails
    writes an `aborted` row with the cost the read spent and stores nothing else; a tick whose
    storing raises part way writes an `aborted` row, and what it stored before the raise stays.
    A finding on a work page whose gist relation is `challenges` gains `CHALLENGE_BONUS`
    importance, up to 10; a finding worth saying with importance of at least
    `importance_to_speak` goes to the proposal gate as a priority-1 injection. A finding worth
    saying below `importance_to_speak` waits on the shelf through `wait`.
    """

    def __init__(
        self,
        policy: AdmissionPolicy,
        curiosity: Curiosity,
        tick: WikiReadTick,
        log: HeartbeatLog,
        proposals: ProposalPort,
        faces: FaceSourcePort | None,
        gateway: ClaudeGateway,
        turns: TurnLog,
        personality: PersonalityStore,
        bus: EventBus,
        config: HeartbeatConfig,
        source_weight: float,
        wait: Callable[[str, str, str], Awaitable[Any]] | None = None,
    ) -> None:
        self._policy = policy
        self._curiosity = curiosity
        self._tick = tick
        self._log = log
        self._proposals = proposals
        self._faces = faces
        self._gateway = gateway
        self._turns = turns
        self._personality = personality
        self._bus = bus
        self._config = config
        self._source_weight = source_weight
        self._wait = wait
        self._open: set[str] = set()
        self._backoff = 1
        self._last_tick_ts: float | None = None

    async def run(self) -> None:
        """Follows conversations and ticks under admission until cancelled.

        Returns at once when the heartbeat is disabled.
        """
        if not self._config.enabled:
            return
        subscription = self._bus.subscribe(ConversationStarted, ConversationEnded)
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self._follow(subscription))
                group.create_task(self._schedule())
        finally:
            subscription.close()

    async def step(self, now: float) -> float:
        """Checks admission at `now` and runs one tick when admitted and a page is due.

        Args:
            now: The wall-clock time of the check.

        Returns:
            The seconds until the next check worth making.
        """
        last_turns = await self._turns.recent(1)
        last_user_turn = await self._turns.last_user_turn()
        admission = self._policy.decide(
            now,
            datetime.fromtimestamp(now),
            last_turns[0].t_end if last_turns else None,
            last_user_turn.t_end if last_user_turn is not None else None,
            self._faces.latest_state() if self._faces is not None else None,
            await self._gateway.allows("heartbeat"),
            self._last_tick_ts,
            self._backoff,
            bool(self._open),
        )
        if not admission.admit:
            logger.debug("Heartbeat held: {}", admission.reason)
            return admission.next_check_s
        starts = await self._curiosity.next_reads(self._config.parallel)
        if not starts:
            logger.debug("Heartbeat held: reading paused")
            return POLL_S
        self._last_tick_ts = now
        await asyncio.gather(*(self._run_tick(start, now) for start in starts))
        return admission.next_check_s

    async def _schedule(self) -> None:
        while True:
            await asyncio.sleep(min(await self.step(time.time()), POLL_S))

    async def _follow(self, subscription: Subscription) -> None:
        async for event in subscription:
            match event:
                case ConversationStarted():
                    self._open.add(event.conversation_id)
                case ConversationEnded():
                    self._open.discard(event.conversation_id)
                    self._backoff = 1

    async def _run_tick(self, start: ReadStart, now: float) -> None:
        tick_id = new_id("H")
        record = HeartbeatRecord(
            tick_id=tick_id,
            tick_type="wiki_read",
            ts=now,
            page=None if start.page is None else str(start.page),
            outcome="aborted",
            summary=None,
            question=None,
            importance=None,
            proposal_id=None,
            cost_usd=None,
        )
        read, cost_usd = await self._tick.run(start, tick_id)
        record = record.model_copy(update={"cost_usd": cost_usd})
        if read is not None:
            page = Path(read.page.path)
            record = record.model_copy(update={"page": str(page)})
            try:
                record = await self._stored(read, record, start, page, now)
            except Exception:
                logger.exception(
                    "Heartbeat tick {} on {}: its read failed to store", tick_id, record.page
                )
        logger.info("Heartbeat tick {} on {}: {}", tick_id, record.page, record.outcome)
        await self._log.append(record)
        self._bus.publish(HeartbeatTicked(ts=time.time(), record=record))

    async def _stored(
        self,
        read: WikiRead,
        record: HeartbeatRecord,
        start: ReadStart,
        page: Path,
        now: float,
    ) -> HeartbeatRecord:
        tick_id = record.tick_id
        outcome = read.outcome
        prediction, quoted, appraisal = self._records(
            read.page, read.prediction, outcome, tick_id, now
        )
        await self._curiosity.remember(start, page, read.outcome)
        if outcome.outcome == "quiet":
            self._backoff = min(self._backoff * 2, MAX_BACKOFF)
        if outcome.outcome == "finding" and _challenges(read.page, outcome):
            outcome = outcome.model_copy(
                update={"importance": min(outcome.importance + CHALLENGE_BONUS, 10)}
            )
        await self._personality.append_prediction(prediction)
        if quoted:
            grade = outcome.grade.model_copy(update={"prediction_id": prediction.prediction_id})
            await self._personality.grade_prediction(grade, True)
        else:
            logger.info("Heartbeat tick {} stores no grade: no quote found in the page", tick_id)
        if appraisal is not None:
            await self._personality.append_appraisals([appraisal])
        return record.model_copy(
            update={
                "outcome": outcome.outcome,
                "summary": outcome.summary,
                "question": outcome.question,
                "importance": outcome.importance,
                "proposal_id": await self._propose(outcome, tick_id, page, now),
                "gist": outcome.gist,
                "prediction_id": prediction.prediction_id,
                "appraisal_id": None if appraisal is None else appraisal.appraisal_id,
            }
        )

    def _records(
        self,
        page: WikiPage,
        draft: PredictionDraft,
        outcome: HeartbeatOutcome,
        tick_id: str,
        now: float,
    ) -> tuple[Prediction, bool, Appraisal | None]:
        prediction = Prediction(
            prediction_id=new_id("PR"),
            ts=now,
            topic=draft.topic,
            source_ref=page.path,
            text=draft.text,
            outcome=None,
            evidence_quote=None,
            graded_ts=None,
            quote_verified=None,
        )
        quoted = outcome.grade is not None and _occurs(outcome.grade.evidence_quote, page.text)
        if outcome.appraisal is None:
            return prediction, quoted, None
        if outcome.appraisal.salience not in SALIENCE_FACTOR:
            logger.info(
                "Appraisal of tick {} with salience {} stays unstored",
                tick_id,
                outcome.appraisal.salience,
            )
            return prediction, quoted, None
        fields = outcome.appraisal.model_dump(exclude={"humour_type"})
        appraisal = Appraisal(
            **{
                **fields,
                "appraisal_id": new_id("A"),
                "ts": now,
                "source_kind": "heartbeat_read",
                "source_ref": page.path,
                "conversation_id": None,
                "prediction_id": prediction.prediction_id,
                "prediction_outcome": outcome.grade.outcome if quoted else None,
                "weight": self._source_weight * SALIENCE_FACTOR[outcome.appraisal.salience],
                "model": MODEL,
                "effort": "low",
                "run_id": tick_id,
            }
        )
        return prediction, quoted, appraisal

    async def _propose(
        self, outcome: HeartbeatOutcome, tick_id: str, page: Path, now: float
    ) -> str | None:
        if not outcome.worth_saying or outcome.importance < self._config.importance_to_speak:
            if outcome.worth_saying and self._wait is not None:
                await self._wait("heartbeat", tick_id, outcome.summary)
            return None
        proposal = SpeechProposal(
            proposal_id=new_id("Q"),
            source="heartbeat",
            source_ref=tick_id,
            priority=1,
            injection=Injection(
                kind="heartbeat",
                lines=[
                    SignalRenderer().render(
                        [SignalLine(tag="Context", label=None, text=outcome.instruction)]
                    )
                ],
                source_ref=tick_id,
            ),
            evidence_ids=[str(page)],
            created_ts=now,
            expires_ts=now + PROPOSAL_TTL_S,
        )
        verdict = await self._proposals.propose_speech(proposal)
        logger.info("Heartbeat proposal {} {}", proposal.proposal_id, verdict)
        return proposal.proposal_id


def _challenges(page: WikiPage, outcome: HeartbeatOutcome) -> bool:
    return (
        page.level == "source"
        and outcome.gist is not None
        and outcome.gist.relation == "challenges"
    )


def _occurs(quote: str, text: str) -> bool:
    needle = " ".join(quote.split()).casefold()
    return bool(needle) and needle in " ".join(text.split()).casefold()
