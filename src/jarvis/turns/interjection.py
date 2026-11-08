import asyncio
from collections.abc import AsyncIterator, Callable

from loguru import logger

from jarvis.contracts import (
    ResponderPort,
    SpeechOutputPort,
    SpeechProposal,
    SpokenClause,
)
from jarvis.ids import new_id
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_recorder import TurnRecorder


class Interjection:
    """The delivery of an accepted proposal, run as the current reply.

    Verbatim text is spoken as is and an instruction is phrased by the responder. The proposal is
    marked delivered and the assistant turn is written with `end_of_turn_mode="proactive"` and,
    for a worker, the task id. A delivery that raises is logged at ERROR. Every delivery ends
    by returning the controller to `idle`. Time comes from `now`.
    """

    def __init__(
        self,
        runner: ReplyRunner,
        recorder: TurnRecorder,
        queue: ProposalQueue,
        speech_out: SpeechOutputPort,
        responder: ResponderPort,
        now: Callable[[], float],
    ):
        self._runner = runner
        self._recorder = recorder
        self._queue = queue
        self._speech_out = speech_out
        self._responder = responder
        self._now = now

    async def deliver(self, proposal: SpeechProposal, started_ts: float):
        """Speaks `proposal`, started at `started_ts`, and writes its turn."""
        me = asyncio.current_task()
        try:
            utterance_id = new_id("U")
            clauses = (
                _phrased(self._responder.deliver(proposal))
                if proposal.text is None
                else _clause(proposal.text)
            )
            result = await self._speech_out.say(clauses, utterance_id)
            self._queue.delivered(proposal, self._now())
            await self._recorder.reply(
                [result],
                started_ts,
                None,
                end_of_turn_mode="proactive",
                bridge_source=None,
                bridge_text=None,
                task_id=proposal.source_ref if proposal.source == "worker" else None,
                injected_ids=[],
            )
        except Exception:
            logger.exception("Delivering {} failed", proposal.proposal_id)
        finally:
            self._runner.finish(me)


async def _clause(text: str) -> AsyncIterator[SpokenClause]:
    yield SpokenClause(text=text, lane="answer")


async def _phrased(chunks: AsyncIterator[str]) -> AsyncIterator[SpokenClause]:
    async for text in chunks:
        yield SpokenClause(text=text, lane="answer")
