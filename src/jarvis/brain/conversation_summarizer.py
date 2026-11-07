import re

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway

ROLE = "sleep_agent"
ERROR_PAYLOAD = re.compile(r'^\{\s*"(error|type)"\s*:', re.IGNORECASE)


class ConversationSummarizer:
    """Folds the earlier part of a live conversation into its rolling summary, one Sonnet query.

    The query runs in a fresh session on `handover_summary.md` with no tools, `max_turns=1`,
    effort low and a cap of `max_budget_usd`, metered under the responder job it hands over from.
    Its working directory is `<run_dir>/sleep_agent/`.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        max_budget_usd: The USD cap of each session, `responder.summary_budget_usd`.
    """

    def __init__(self, gateway: ClaudeGateway, prompts: PromptLibrary, max_budget_usd: float):
        self._gateway = gateway
        self._prompts = prompts
        self._max_budget_usd = max_budget_usd

    async def summarize(self, summary: str | None, lines: list[str], job_id: str) -> str:
        """Returns the summary of the conversation up to the end of `lines`.

        Args:
            summary: The summary of the conversation before `lines`, if any.
            lines: The exchanges that follow `summary`, one speaker line each.
            job_id: The responder job the summary hands over from.

        Returns:
            The new summary.

        Raises:
            ValueError: The reply is an error, empty, or an error payload.
        """
        system_prompt = self._prompts.file("handover_summary")
        cwd = system_prompt.parents[1] / ROLE
        cwd.mkdir(parents=True, exist_ok=True)
        message = "\n\n".join(
            [
                f"Summary so far:\n{summary or 'none, this is the start of the conversation'}",
                "The conversation that follows it:\n" + "\n".join(lines),
            ]
        )
        session = await self._gateway.open(
            ROLE,
            "low",
            job_id,
            system_prompt=system_prompt,
            cwd=cwd,
            max_turns=1,
            max_budget_usd=self._max_budget_usd,
            stateless=True,
        )
        try:
            text, result = await session.text(message)
        finally:
            await session.close()
        text = text.strip()
        if result.is_error or not text or ERROR_PAYLOAD.match(text):
            raise ValueError(f"Handover summary is unusable: {text[:200]!r}")
        return text
