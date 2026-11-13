from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.lessons.rule_escalation import RuleEscalation
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult


class OpusEscalation:
    """Sends one flagged lessons item to Opus with its block and reply format.

    The pass named `label` names itself in the log lines. A refusal at the daily cap
    (`RuntimeError`) stops the remaining escalations of the pass; any other failure leaves the
    item for the next `period`. With `escalate` None, every item waits.

    Args:
        escalate: The Opus escalation path, or None to leave each flagged item waiting.
        label: The pass's name in the log lines, such as `nightly`.
        period: The interval a failed item waits for, such as `night`.
    """

    def __init__(
        self,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]] | None,
        label: str,
        period: str,
    ) -> None:
        self._escalate = escalate
        self._label = label
        self._period = period

    async def ask(
        self, item: RuleEscalation, block: str, format_line: str, job_id: str
    ) -> tuple[str | None, float | None, bool]:
        """Returns the answer, its cost and whether the remaining escalations stop.

        Args:
            item: The flagged item with its question.
            block: The item's block as the pass's query showed it.
            format_line: The reply format Opus answers in.
            job_id: The pass's job.
        """
        if self._escalate is None:
            logger.info("Lessons item {} waits: no escalation path", item.item)
            return None, None, False
        request = EscalationRequest(
            origin_role="lessons",
            origin_job_id=job_id,
            question=item.question,
            evidence=f"{block}\n\n{format_line}",
            effort="high",
        )
        logger.info("Lessons {} escalates {} to Opus", self._label, request.escalation_id)
        logger.debug(
            "Lessons {} escalates {} to Opus: {} ({})",
            self._label,
            request.escalation_id,
            item.question,
            item.reason,
        )
        try:
            answer = await self._escalate(request)
        except RuntimeError as error:
            logger.warning("Escalation {} refused: {}", request.escalation_id, error)
            return None, None, True
        except Exception as error:
            logger.opt(exception=error).warning(
                "Escalation {} failed; {} waits for the next {}: {}",
                request.escalation_id,
                item.item,
                self._period,
                error,
            )
            return None, None, False
        return answer.answer, answer.cost_usd, False
