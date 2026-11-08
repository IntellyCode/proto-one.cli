from pathlib import Path

from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult


class EscalationRunner:
    """Answers one escalation with one Opus query in its own tool-free session.

    Args:
        gateway: The Claude gateway.
        prompt: The system prompt file.
        cwd: The working directory of the session.
        max_budget_usd: The USD cap of each session, `workers.escalation_budget_usd`.
    """

    def __init__(self, gateway: ClaudeGateway, prompt: Path, cwd: Path, max_budget_usd: float):
        self._gateway = gateway
        self._prompt = prompt
        self._cwd = cwd
        self._max_budget_usd = max_budget_usd

    async def run(self, request: EscalationRequest) -> EscalationResult:
        """Sends the question and evidence of `request` and returns the reply text as the answer."""
        text, result = await self._gateway.ask_once(
            "escalation",
            f"Flagged by the {request.origin_role} pass.\n\n"
            f"Question: {request.question}\n\nEvidence:\n{request.evidence}",
            self._prompt,
            self._cwd,
            self._max_budget_usd,
            effort=request.effort,
            job_id=request.escalation_id,
        )
        return EscalationResult(
            escalation_id=request.escalation_id, answer=text, cost_usd=result.cost_usd
        )
