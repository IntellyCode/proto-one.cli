import re

from loguru import logger

from jarvis.contracts import SignalLine
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.one_shot import OneShot
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.sleep.sentence_verdict import SentenceVerdict
from jarvis.sleep.sentence_verdicts import SentenceVerdicts

SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


class SentenceCheck:
    """Judges numbered items against context under a rule, in one Haiku query.

    The query runs under role `verifier` at effort low, with no tools and a cap of
    `max_budget_usd`, through `OneShot`, on the rendered prompt named by
    `rule_prompt`. Its working directory is `verifier/` inside the run directory of `prompts`.

    `cost_usd` holds the summed USD cost of the queries the object ran, a query
    whose reply fails to parse included.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        max_budget_usd: The USD cap of each session.
    """

    def __init__(
        self, gateway: ClaudeGateway, prompts: PromptLibrary, max_budget_usd: float
    ) -> None:
        self._gateway = gateway
        self._prompts = prompts
        self._max_budget_usd = max_budget_usd
        self.cost_usd = 0.0

    async def check(
        self,
        items: list[str],
        context: str,
        rule: str,
        job_id: str,
        *,
        rule_prompt: str = "sentence_check",
    ) -> list[SentenceVerdict]:
        """Returns one verdict per item, in item order.

        An item the reply leaves without a verdict is unsupported. An empty `items` returns an
        empty list with no query.

        Args:
            items: The items to judge, such as sentences or revision texts.
            context: The text the items are judged against.
            rule: The rule that decides support; an empty rule leaves the rule prompt to decide.
            job_id: The job the query is metered under.
            rule_prompt: The name of the rendered prompt that carries the check's instructions.

        Returns:
            The verdicts, `index` counting from 0.
        """
        if not items:
            return []
        system_prompt = self._prompts.file(rule_prompt)
        text, result = await OneShot(
            self._gateway,
            "verifier",
            lambda: system_prompt,
            system_prompt.parents[1] / "verifier",
            self._max_budget_usd,
            "low",
        ).text(_prompt(items, context, rule), job_id)
        self.cost_usd += result.cost_usd or 0.0
        reply = JsonReply.parse(text, SentenceVerdicts)
        verdicts = {verdict.index: verdict for verdict in reply.verdicts}
        missing = [index for index in range(len(items)) if index not in verdicts]
        if missing:
            logger.warning("Sentence check {} gave no verdict for items {}", job_id, missing)
        return [
            verdicts.get(index, SentenceVerdict(index=index, supported=False, evidence=""))
            for index in range(len(items))
        ]

    @staticmethod
    def split(text: str) -> list[str]:
        """Returns the sentences of `text`, split after `.`, `!` or `?` before a new sentence."""
        return [sentence for sentence in SENTENCE_END.split(text.strip()) if sentence]


def _prompt(items: list[str], context: str, rule: str) -> str:
    lines = [SignalLine(tag="Context", label=None, text=f"Rule: {rule}")] if rule else []
    lines.append(SignalLine(tag="Context", label=None, text=f"Evidence:\n{context}"))
    lines += [
        SignalLine(tag="Memory", label=None, text=f"[{index}] {item}")
        for index, item in enumerate(items)
    ]
    return SignalRenderer().render(lines)


SentenceChecker = SentenceCheck
