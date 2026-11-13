from loguru import logger

from jarvis.contracts import GistDraft, WikiPage
from jarvis.contracts.literals import Role
from jarvis.sleep.gist_writer import GistWriter
from jarvis.sleep.sentence_checker import SentenceCheck

GIST_RULE = (
    "a fair paraphrase or summary of the page's claims counts as supported; a claim absent from "
    "the page or contradicting it is unsupported"
)


class GistVerifier:
    """Checks every sentence of a gist against its page, with one rewrite after a failure.

    The sentences go to `SentenceCheck` with the page material as evidence under `GIST_RULE`.
    A draft whose sentences all pass is kept; a draft with a failing sentence goes to
    `GistWriter.rewrite`, which names the failing sentences, and the rewrite is checked once more.
    """

    def __init__(self, checker: SentenceCheck, writer: GistWriter) -> None:
        self._checker = checker
        self._writer = writer

    async def verify(self, draft: GistDraft, page: WikiPage, role: Role) -> GistDraft | None:
        """Returns the draft that `page` supports sentence by sentence, or None.

        Args:
            draft: The gist to check.
            page: The page the gist remembers.
            role: The role the rewrite runs under.

        Returns:
            `draft` when every sentence passes, the rewrite when every sentence of the rewrite
            passes, and None when the rewrite fails too.
        """
        failing = await self._failing(draft, page)
        if not failing:
            return draft
        logger.info("Gist of {} fails {} sentences; rewriting", page.path, len(failing))
        rewritten = await self._writer.rewrite(draft, page, failing, role)
        failing = await self._failing(rewritten, page)
        if not failing:
            return rewritten
        logger.info("Gist of {} fails {} sentences again", page.path, len(failing))
        logger.debug("Gist of {} fails again: {}", page.path, " | ".join(failing))
        return None

    async def _failing(self, draft: GistDraft, page: WikiPage) -> list[str]:
        sentences = SentenceCheck.split(draft.text)
        verdicts = await self._checker.check(
            sentences, GistWriter.material(page), GIST_RULE, page.path
        )
        return [
            sentence
            for sentence, verdict in zip(sentences, verdicts, strict=True)
            if not verdict.supported
        ]
