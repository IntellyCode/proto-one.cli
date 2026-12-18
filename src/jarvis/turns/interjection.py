import asyncio
from collections.abc import Callable

from loguru import logger

from jarvis.contracts import (
    Injection,
    ResponderPort,
    SpeechOutputPort,
    SpeechProposal,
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
    said: `deliver` writes it with `end_of_turn_mode="proactive"`. A delivery whose query
    reached System 1's session marks the proposal delivered, a told-silent answer and a cut
    reply included, since its lines are in the session. A delivery that raises or loses its
    stream is logged, and its proposal stays out of the delivery ledger. Every delivery ends by
    returning the controller to `idle`. A written answer records its assistant turn on the text
    channel while `typed.on` is set. Time comes from `now`.
    """

    def __init__(
        self,
        runner: ReplyRunner,
        recorder: TurnRecorder,
        queue: ProposalQueue,
        speech_out: SpeechOutputPort,
        typed: TypedMode,
        responder: ResponderPort,
        now: Callable[[], float],
    ):
        self._runner = runner
        self._recorder = recorder
        self._queue = queue
        self._speech_out = speech_out
        self._typed = typed
        self._responder = responder
        self._now = now

    async def deliver(self, proposal: SpeechProposal, started_ts: float):
        """Delivers `proposal`, started at `started_ts`, and writes its turn."""
        delivered = await self._run(proposal.injection, started_ts)
        if delivered or self._responder.streamed(proposal.injection):
            self._queue.delivered(proposal, self._now())

    async def retell(self, injection: Injection, started_ts: float):
        """Delivers the catch-up `injection` of an unheard reply, started at `started_ts`."""
        await self._run(injection, started_ts)

    async def _run(self, injection: Injection, started_ts: float) -> bool:
        """Speaks the answer to `injection` and returns whether the delivery completed."""
        me = asyncio.current_task()
        reply = SpokenReply(self._speech_out, self._responder.voice)
        self._runner.attach(me, reply)
        completed = False
        record: TurnRecord | None = None
        try:
            conversation_id = await self._recorder.conversation(started_ts)
            if not self._runner.is_current(me):
                return completed
            reply.start(self._responder.inject(injection, conversation_id))
            await reply.speak()
            self._responder.lines_played(reply.played_ids)
            completed = not reply.failed
            if completed and reply.said:
                humour_types = reply.humour_types
                record = await self._recorder.reply(
                    reply.results,
                    started_ts,
                    None,
                    end_of_turn_mode="proactive",
                    source="agent_report" if injection.kind == "agent" else "interjection",
                    bridge_source=None,
                    bridge_text=None,
                    task_id=None,
                    injected_ids=[],
                    humour_types=humour_types,
                    humour_clause_indices=reply.humour_clauses[: len(humour_types)],
                    raw_text=reply.text or None,
                    channel="text" if self._typed.on else None,
                )
                logger.debug(
                    "Interjection delivered: source={} turn={}",
                    injection.source_ref,
                    record.turn_id,
                )
        except Exception:
            logger.exception("Delivering {} failed", injection.source_ref)
        finally:
            await reply.close()
            self._runner.finish(me)
        return completed
