from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.contracts.literals import Role
from jarvis.lessons.rule_escalation import RuleEscalation
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult


class OpusEscalation:
    """Sends one flagged item of a maintenance pass to Opus with its block and reply format.

    The role named `origin_role` records the request and opens each log line; the pass named
    `label` follows it. A refusal at the daily cap (`RuntimeError`) stops the remaining
    escalations of the pass; any other failure leaves the item for the next `period`. With
    `escalate` None, every item waits.

    Args:
        escalate: The Opus escalation path, or None to leave each flagged item waiting.
        origin_role: The role the escalation is recorded under, such as `lessons`.
        label: The pass's name in the log lines, such as `nightly`.
        period: The interval a failed item waits for, such as `night`.
    """

    def __init__(
        self,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]] | None,
        origin_role: Role,
        label: str,
        period: str,
    ) -> None:
        self._escalate = escalate
        self._origin_role = origin_role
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
            logger.info("{} item {} waits: no escalation path", self._origin_role, item.item)
            return None, None, False
        request = EscalationRequest(
            origin_role=self._origin_role,
            origin_job_id=job_id,
            question=item.question,
            evidence=f"{block}\n\n{format_line}",
            effort="high",
        )
        logger.info(
            "{} {} escalates {} to Opus", self._origin_role, self._label, request.escalation_id
        )
        logger.debug(
            "{} {} escalates {} to Opus: {} ({})",
            self._origin_role,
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
