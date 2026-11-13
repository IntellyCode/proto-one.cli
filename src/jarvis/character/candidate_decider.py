from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.character.candidate_decision import CandidateDecision
from jarvis.character.candidate_prompts import REPLY_FORMAT, CandidatePrompts
from jarvis.config.character_config import CharacterConfig
from jarvis.contracts import Trait, TraitRevision
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult


class CandidateDecider:
    """Runs the character pass's decision queries and the escalation of a flagged candidate.

    `decide` opens one session at effort medium in role `personality` and asks one query per
    block, in block order, the first query carrying the shared header. `escalations` sends the
    first flagged decision with its record to Opus at effort high, replaces it with the answer
    and marks every later flagged candidate as waiting.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        escalate: The worker pool's escalation callable.
        render: The renderer of the decision queries.
        config: The character layer's settings.
        cwd: The working directory of the decision session.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]],
        render: CandidatePrompts,
        config: CharacterConfig,
        cwd: Path,
    ) -> None:
        self._gateway = gateway
        self._prompts = prompts
        self._escalate = escalate
        self._render = render
        self._config = config
        self._cwd = cwd

    async def decide(
        self, blocks: list[str], traits: dict[str, Trait], job_id: str
    ) -> dict[int, CandidateDecision]:
        """Returns one decision per block, keyed by block index."""
        self._cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            "personality",
            "medium",
            job_id,
            system_prompt=self._prompts.file("personality_character"),
            cwd=self._cwd,
            max_budget_usd=self._config.weekly_budget_usd,
        )
        decisions = {}
        try:
            for k, block in enumerate(blocks):
                prompt = f"{await self._render.header(traits)}\n{block}" if k == 0 else block
                text, _ = await session.text(prompt)
                decisions[k] = JsonReply.parse(text, CandidateDecision)
        finally:
            await session.close()
        return decisions

    async def escalations(
        self,
        due: list[Trait],
        decisions: dict[int, CandidateDecision],
        blocks: list[str],
        histories: dict[str, list[TraitRevision]],
        job_id: str,
    ) -> tuple[dict[int, tuple[CandidateDecision, str]], set[int]]:
        """Returns the escalated decisions by index and the indices that wait for next week."""
        escalated: dict[int, tuple[CandidateDecision, str]] = {}
        waiting: set[int] = set()
        for k, trait in enumerate(due):
            decision = decisions[k]
            flagged = decision.op != "decline" and (
                trait.family == "character"
                or (trait.stage == "seed" and decision.op == "reword")
                or any(
                    r.op == "revert" and r.author == "personality:verify"
                    for r in histories[trait.trait_id]
                )
            )
            if not flagged:
                continue
            if escalated or waiting:
                waiting.add(k)
                logger.info("Flagged candidate {} waits for next week", trait.trait_id)
                continue
            request = EscalationRequest(
                origin_role="personality",
                origin_job_id=job_id,
                question=(
                    f"Decide the due trait candidate {trait.trait_id} of family {trait.family} "
                    f"from its record, as Jarvis in its own words. {REPLY_FORMAT}"
                ),
                evidence=(
                    f"{blocks[k]}\n\nThe weekly pass decided:\n{decision.model_dump_json()}"
                ),
                effort="high",
            )
            logger.info(
                "Character pass escalates {} to Opus as {}", trait.trait_id, request.escalation_id
            )
            try:
                result = await self._escalate(request)
            except RuntimeError as error:
                waiting.add(k)
                logger.warning("Escalation {} refused: {}", request.escalation_id, error)
                continue
            reply = JsonReply.parse(result.answer, CandidateDecision)
            escalated[k] = (reply, result.escalation_id)
        return escalated, waiting
