from loguru import logger

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sleep.sentence_verdict import SentenceVerdict
from jarvis.sleep.sentence_verdicts import SentenceVerdicts


class RevisionVerifier:
    """Checks trait revisions against the constitution and their cited quotes, in one Haiku query.

    The query runs under role `verifier` at effort low, with no tools, `max_turns=1` and a cap of
    `max_budget_usd`, on the rendered `personality_verify.md` prompt. A revision passes when its
    text contradicts no Commitment or Boundary and the cited appraisals support every clause; the
    verdict's `evidence` quotes the contradicted line or names the unsupported clause.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        max_budget_usd: The USD cap of each session, `character.verify_budget_usd`.
    """

    def __init__(self, gateway: ClaudeGateway, prompts: PromptLibrary, max_budget_usd: float):
        self._gateway = gateway
        self._prompts = prompts
        self._max_budget_usd = max_budget_usd

    async def verify(
        self, texts: list[str], evidence: list[str], constitution: str, job_id: str
    ) -> list[SentenceVerdict]:
        """Returns one verdict per revision text, in order.

        A revision the reply leaves without a verdict fails. An empty `texts` returns an empty
        list with no query.

        Args:
            texts: The trait text of each revision.
            evidence: The cited appraisals of each revision, rendered.
            constitution: The Commitments and Boundaries.
            job_id: The job the query is metered under.
        """
        if not texts:
            return []
        system_prompt = self._prompts.file("personality_verify")
        cwd = system_prompt.parents[1] / "verifier"
        cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            "verifier",
            "low",
            job_id,
            system_prompt=system_prompt,
            cwd=cwd,
            max_turns=1,
            max_budget_usd=self._max_budget_usd,
            stateless=True,
        )
        revisions = "\n\n".join(
            f"[{index}] {text}\n    cited appraisals:\n{cited}"
            for index, (text, cited) in enumerate(zip(texts, evidence, strict=True))
        )
        try:
            text, _ = await session.text(
                f"Constitution:\n{constitution}\n\nRevisions:\n{revisions}"
            )
        finally:
            await session.close()
        verdicts = {v.index: v for v in JsonReply.parse(text, SentenceVerdicts).verdicts}
        missing = [index for index in range(len(texts)) if index not in verdicts]
        if missing:
            logger.warning("Revision verify {} gave no verdict for {}", job_id, missing)
        return [
            verdicts.get(index, SentenceVerdict(index=index, supported=False, evidence=""))
            for index in range(len(texts))
        ]
