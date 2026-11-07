import re

from loguru import logger

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sleep.sentence_verdict import SentenceVerdict
from jarvis.sleep.sentence_verdicts import SentenceVerdicts

SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


class SentenceChecker:
    """Judges numbered sentences against evidence under a rule, in one Haiku query.

    The query runs under role `verifier` at effort low, with no tools, `max_turns=1` and a cap of
    `max_budget_usd`, on the rendered `sentence_check.md` prompt. Its working directory is
    `verifier/` inside the run directory of `prompts`.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        max_budget_usd: The USD cap of each session, `sleep.check_budget_usd`.
    """

    def __init__(self, gateway: ClaudeGateway, prompts: PromptLibrary, max_budget_usd: float):
        self._gateway = gateway
        self._prompts = prompts
        self._max_budget_usd = max_budget_usd

    async def check(
        self, sentences: list[str], evidence: str, rule: str, job_id: str
    ) -> list[SentenceVerdict]:
        """Returns one verdict per sentence, in sentence order.

        A sentence the reply leaves without a verdict is unsupported. An empty `sentences`
        returns an empty list with no query.

        Args:
            sentences: The sentences to judge.
            evidence: The text the sentences are judged against.
            rule: The rule that decides support.
            job_id: The job the query is metered under.

        Returns:
            The verdicts, `index` counting from 0.
        """
        if not sentences:
            return []
        system_prompt = self._prompts.file("sentence_check")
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
        try:
            text, _ = await session.text(_prompt(sentences, evidence, rule))
        finally:
            await session.close()
        verdicts = {
            verdict.index: verdict for verdict in JsonReply.parse(text, SentenceVerdicts).verdicts
        }
        missing = [index for index in range(len(sentences)) if index not in verdicts]
        if missing:
            logger.warning("Sentence check {} gave no verdict for sentences {}", job_id, missing)
        return [
            verdicts.get(index, SentenceVerdict(index=index, supported=False, evidence=""))
            for index in range(len(sentences))
        ]

    @staticmethod
    def split(text: str) -> list[str]:
        """Returns the sentences of `text`, split after `.`, `!` or `?` before a new sentence."""
        return [sentence for sentence in SENTENCE_END.split(text.strip()) if sentence]


def _prompt(sentences: list[str], evidence: str, rule: str) -> str:
    numbered = "\n".join(f"[{index}] {sentence}" for index, sentence in enumerate(sentences))
    return f"Rule: {rule}\n\nEvidence:\n{evidence}\n\nSentences:\n{numbered}"
