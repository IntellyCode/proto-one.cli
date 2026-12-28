import asyncio
from collections.abc import Callable

from loguru import logger

from jarvis.contracts import (
    ResponderPort,
    SpeechOutputPort,
    TurnRecord,
    TurnSource,
    TypedMode,
)
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.spoken_reply import SpokenReply
from jarvis.turns.turn_recorder import TurnRecorder

RETRY_S = 60.0
"""The assumed wait before Jarvis starts a turn of its own again after one that failed."""


class Interjection:
    """The turn Jarvis starts for the waiting notices, spoken as the current reply.

    `Responder.inject` answers them in the conversation of `started_ts`, and the voice speaks its
    sentences, queued behind any audio that still plays. An answer of `<|nothing|>` is silent and
    leaves the turn log as it is. The assistant turn is written when something was said, with
    `end_of_turn_mode="proactive"`, on the text channel while `typed.on` is set. A turn that runs
    to its end is reported heard to the responder; the controller reports a cut one. A turn that
    fails postpones the next by `RETRY_S`: `due` reads whether Jarvis may start one, which it
    may as well once a query completes after a failed query. Every turn ends by returning the
    controller to `idle`. Time comes from `now`.
    """

    def __init__(
        self,
        runner: ReplyRunner,
        recorder: TurnRecorder,
        speech_out: SpeechOutputPort,
        typed: TypedMode,
        responder: ResponderPort,
        now: Callable[[], float],
    ):
        self._runner = runner
        self._recorder = recorder
        self._speech_out = speech_out
        self._typed = typed
        self._responder = responder
        self._now = now
        self._retry_ts = 0.0
        self._failed = False

    def due(self, now: float) -> bool:
        """Returns whether Jarvis may start a turn of its own at `now`."""
        return now >= self._retry_ts or (self._failed and not self._responder.failing)

    def postpone(self, failed: bool = False):
        """Puts the next turn Jarvis starts `RETRY_S` ahead, `failed` after a failed query."""
        self._retry_ts = self._now() + RETRY_S
        self._failed = failed

    async def deliver(self, source: TurnSource, started_ts: float):
        """Speaks the turn about the waiting notices, started at `started_ts`, and writes it."""
        me = asyncio.current_task()
        reply = SpokenReply(self._speech_out, self._responder.voice)
        self._failed = False
        try:
            conversation_id = await self._recorder.conversation(started_ts)
            if not self._runner.is_current(me):
                return
            reply.start(self._responder.inject(conversation_id))
            await reply.speak()
            self._responder.lines_played(reply.played_ids)
            if reply.said and not reply.failed:
                record = await self._write(reply, source, started_ts)
                logger.debug("Interjection delivered: turn={}", record and record.turn_id)
            if not self._runner.is_current(me):
                return
            if reply.failed or self._responder.failing:
                self.postpone(failed=self._responder.failing)
            else:
                await self._responder.injection_heard()
        except Exception:
            logger.exception("The turn about the notices failed")
            self.postpone()
        finally:
            await reply.close()
            self._runner.finish(me)

    async def _write(
        self, reply: SpokenReply, source: TurnSource, started_ts: float
    ) -> TurnRecord | None:
        humour_types = reply.humour_types
        return await self._recorder.reply(
            reply.results,
            started_ts,
            None,
            end_of_turn_mode="proactive",
            source=source,
            bridge_source=None,
            bridge_text=None,
            task_id=None,
            injected_ids=[],
            humour_types=humour_types,
            humour_clause_indices=reply.humour_clauses[: len(humour_types)],
            raw_text=reply.text or None,
            channel="text" if self._typed.on else None,
        )
