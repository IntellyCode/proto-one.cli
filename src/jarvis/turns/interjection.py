import asyncio
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.contracts import (
    EndOfTurnMode,
    Injection,
    ResponderPort,
    SpeechOutputPort,
    SpeechProposal,
    ThoughtFate,
    TurnRecord,
    TypedMode,
)
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.spoken_reply import SpokenReply
from jarvis.turns.turn_recorder import TurnRecorder


class Interjection:
    """System 1's answer to an injection, spoken as the current reply.

    `Responder.inject` answers the injection in the conversation of `started_ts`, and the voice
    speaks its sentences, queued behind any audio that still plays. An answer of `<|nothing|>`
    is silent and leaves the turn log as it is. The assistant turn is written when something was
    said: `deliver` writes it with `end_of_turn_mode="proactive"` and, for a worker or a worker's
    question, the task id. A delivery whose query reached System 1's session marks the proposal
    delivered, a told-silent answer and a cut reply included, since its lines are in the
    session. `repair` runs the injection of a second thought. A reply that a steer repaired
    writes its turn with `end_of_turn_mode="repair"`. Each thought the reply carried and its own
    thought reach `resolved` after the record attempt in every outcome: `voiced` with the written
    turn's id when it spoke, `declined` when the reply stayed current and was silent, `absorbed`
    when the runner cut the reply after its query reached the session, and `None` when the runner
    cut it before. A delivery that raises or loses its stream is logged, and its
    proposal stays out of the delivery ledger. Every delivery ends by returning the controller to
    `idle`. A written answer records its assistant turn on the text channel while `typed.on` is
    set. Time comes from `now` and waits from `sleep`. `presented(question_id, turn_id, ts)`
    hears each worker question whose delivery wrote a turn, with that turn's id and its start
    `ts`. `unpresented(question_id)` hears each worker question whose delivery wrote no turn.
    `closed(proposal)` runs when the delivery task of `proposal` ends; a question whose task was
    cancelled before its first step reaches `unpresented` there.
    """

    def __init__(
        self,
        runner: ReplyRunner,
        recorder: TurnRecorder,
        queue: ProposalQueue,
        speech_out: SpeechOutputPort,
        typed: TypedMode,
        responder: ResponderPort,
        resolved: Callable[[str, ThoughtFate | None, str | None], None],
        now: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        presented: Callable[[str, str, float], None] = lambda question_id, turn_id, ts: None,
        unpresented: Callable[[str], None] = lambda question_id: None,
    ):
        self._runner = runner
        self._recorder = recorder
        self._queue = queue
        self._speech_out = speech_out
        self._typed = typed
        self._responder = responder
        self._resolved = resolved
        self._now = now
        self._sleep = sleep
        self._presented = presented
        self._unpresented = unpresented
        self._entered: set[str] = set()

    async def deliver(self, proposal: SpeechProposal, started_ts: float):
        """Delivers `proposal`, started at `started_ts`, and writes its turn."""
        self._entered.add(proposal.proposal_id)
        task_id = (
            proposal.injection.source_ref
            if proposal.source in ("worker", "question")
            else None
        )
        record: TurnRecord | None = None
        try:
            delivered, record = await self._run(
                proposal.injection, started_ts, "proactive", task_id
            )
            if delivered or self._responder.streamed(proposal.injection):
                self._queue.delivered(proposal, self._now())
        finally:
            if proposal.source == "question":
                if record is not None:
                    self._presented(proposal.source_ref, record.turn_id, record.t_start)
                else:
                    self._unpresented(proposal.source_ref)

    def closed(self, proposal: SpeechProposal):
        """Reports a question proposal whose delivery task ended before `deliver` ran as unheard."""
        if proposal.proposal_id in self._entered:
            self._entered.discard(proposal.proposal_id)
        elif proposal.source == "question":
            self._unpresented(proposal.source_ref)

    async def retell(self, injection: Injection, started_ts: float):
        """Delivers the catch-up `injection` of an unheard reply, started at `started_ts`."""
        await self._run(injection, started_ts, "proactive", None)

    async def repair(self, thought_id: str, injection: Injection, started_ts: float):
        """Delivers the second thought `thought_id` as `injection`, started at `started_ts`."""
        await self._run(injection, started_ts, "repair", None, thought_id)

    async def _run(
        self,
        injection: Injection,
        started_ts: float,
        mode: EndOfTurnMode,
        task_id: str | None,
        thought_id: str | None = None,
    ) -> tuple[bool, TurnRecord | None]:
        """Speaks the answer to `injection`.

        Returns whether the delivery completed and the turn it wrote.
        """
        me = asyncio.current_task()
        reply = SpokenReply(
            self._speech_out,
            self._responder.voice,
            lambda: None,
            self._responder.heard,
            self._sleep,
        )
        self._runner.attach(me, reply)
        completed = False
        record: TurnRecord | None = None
        try:
            conversation_id = await self._recorder.conversation(started_ts)
            if not self._runner.is_current(me):
                return completed, record
            reply.start(self._responder.inject(injection, conversation_id))
            await reply.speak()
            completed = not reply.failed
            if completed and reply.said:
                humour_types = reply.humour_types
                record = await self._recorder.reply(
                    reply.results,
                    started_ts,
                    None,
                    end_of_turn_mode="repair" if reply.repaired else mode,
                    bridge_source=None,
                    bridge_text=None,
                    task_id=task_id,
                    injected_ids=self._responder.last_injected_ids,
                    humour_types=humour_types,
                    humour_clause_indices=reply.humour_clauses[: len(humour_types)],
                    raw_text=reply.text or None,
                    channel="text" if self._typed.on else None,
                )
        except Exception:
            logger.exception("Delivering {} failed", injection.source_ref)
        finally:
            await reply.close()
            self._resolve(reply, record, thought_id, me, injection)
            self._runner.finish(me)
        return completed, record

    def _resolve(
        self,
        reply: SpokenReply,
        record: TurnRecord | None,
        thought_id: str | None,
        me: asyncio.Task[None] | None,
        injection: Injection,
    ):
        turn_id = None if record is None else record.turn_id
        reply.resolve(self._resolved, turn_id)
        if thought_id is None:
            return
        if reply.said:
            self._resolved(thought_id, "voiced", turn_id)
        elif self._runner.is_current(me):
            self._resolved(thought_id, "declined", None)
        elif self._responder.streamed(injection):
            self._resolved(thought_id, "absorbed", None)
        else:
            self._resolved(thought_id, None, None)
