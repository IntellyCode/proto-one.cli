from loguru import logger

from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.ingest_extraction import IngestExtraction
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.marker_resolver import MarkerResolver
from jarvis.sleep.sentence_checker import SentenceChecker

WRITTEN = frozenset({"add", "update"})
UNSUPPORTED = "the conversation leaves open what it refers to."
MARKER_RULE = (
    "A request by the user to remember something states its content as true. A claim that "
    "restates it, with what its words refer to filled in from the transcript, the corrected names "
    "or the related memories, is supported."
)


class FaithfulnessCheck:
    """Checks episode sentences, facts and resolutions against the transcript for what survives.

    Args:
        checker: The sentence checker that judges each claim.
        resolver: The marker resolver that turns a dropped resolution into an unresolved one.
    """

    def __init__(self, checker: SentenceChecker, resolver: MarkerResolver) -> None:
        self._checker = checker
        self._resolver = resolver

    async def check(
        self,
        extraction: IngestExtraction,
        resolutions: list[MarkerResolution],
        evidence: str,
        conversation_id: str,
    ) -> tuple[str, list[FactDraft], list[MarkerResolution]]:
        """Returns the kept episode text, the kept facts and the checked resolutions.

        Unsupported episode sentences leave the text, unsupported facts leave the pass, and an
        unsupported `add` or `update` resolution becomes `unresolved`.

        Args:
            extraction: The ingest query's validated reply.
            resolutions: The marker resolutions after `MarkerResolver.validated`.
            evidence: The evidence the claims are judged against.
            conversation_id: The conversation the pass ingests.
        """
        kept = SentenceChecker.split(extraction.episode.text)
        written = [resolution.text for resolution in resolutions if resolution.outcome in WRITTEN]
        claims = [*kept, *(draft.text for draft in extraction.facts), *written]
        verdicts = await self._checker.check(claims, evidence, MARKER_RULE, conversation_id)
        for claim, verdict in zip(claims, verdicts, strict=True):
            if not verdict.supported:
                logger.info("Sleep pass over {} drops an unsupported claim", conversation_id)
                logger.debug(
                    "Sleep pass over {} drops unsupported claim: {} ({})",
                    conversation_id,
                    claim,
                    verdict.evidence,
                )
        supported = [verdict.supported for verdict in verdicts]
        n_facts = len(kept) + len(extraction.facts)
        episode = " ".join(
            sentence for sentence, ok in zip(kept, supported[: len(kept)], strict=True) if ok
        )
        facts = [
            draft
            for draft, ok in zip(extraction.facts, supported[len(kept) : n_facts], strict=True)
            if ok
        ]
        checks = iter(supported[n_facts:])
        checked = []
        for resolution in resolutions:
            if resolution.outcome in WRITTEN and not next(checks):
                resolution = self._resolver.unresolved(resolution, UNSUPPORTED)
            checked.append(resolution)
        return episode, facts, checked
