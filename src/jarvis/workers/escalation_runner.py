from pathlib import Path

from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult


class EscalationRunner:
    """Answers one escalation with one Opus query in its own tool-free, stateless session.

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
        cwd.mkdir(parents=True, exist_ok=True)

    async def run(self, request: EscalationRequest) -> EscalationResult:
        """Sends the question and evidence of `request` and returns the reply text as the answer."""
        session = await self._gateway.open(
            "escalation",
            request.effort,
            request.escalation_id,
            system_prompt=self._prompt,
            cwd=self._cwd,
            max_turns=1,
            max_budget_usd=self._max_budget_usd,
            stateless=True,
        )
        try:
            text, result = await session.text(
                f"Flagged by the {request.origin_role} pass.\n\n"
                f"Question: {request.question}\n\nEvidence:\n{request.evidence}"
            )
        finally:
            await session.close()
        return EscalationResult(
            escalation_id=request.escalation_id, answer=text, cost_usd=result.cost_usd
        )
