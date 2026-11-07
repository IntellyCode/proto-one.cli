from jarvis.contracts import GistDraft, Memory, WikiPage
from jarvis.contracts.literals import Effort, Role
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply


class GistWriter:
    """Writes, rewrites and revises gists of source pages in one Sonnet query each.

    Every query runs in a fresh session with no tools, `max_turns=1` and a cap of
    `max_budget_usd`, carries the page text inside the message, and returns one `GistDraft`.
    `write` and `rewrite` run at effort low on `gist_write.md`; `revise` runs at effort medium on
    `gist_revise.md`. Each session's working directory is `<run_dir>/<role>/` and its runs are
    metered under the page path.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        max_budget_usd: The USD cap of each session, `sleep.gist_budget_usd`.
    """

    def __init__(self, gateway: ClaudeGateway, prompts: PromptLibrary, max_budget_usd: float):
        self._gateway = gateway
        self._prompts = prompts
        self._max_budget_usd = max_budget_usd

    async def write(self, page: WikiPage, concepts: list[Memory], role: Role) -> GistDraft:
        """Writes the gist of `page`.

        Args:
            page: The page to remember.
            concepts: The active concept gists of the concept pages `page` links to.
            role: The role the query runs and is metered under.

        Returns:
            The draft.
        """
        frames = "\n".join(f"- {_slug(gist)}: {gist.text}" for gist in concepts) or "none"
        message = (
            f"Concept gists of the concepts this page links to:\n{frames}\n\n"
            f"{GistWriter.material(page)}"
        )
        return await self._ask(role, "low", "gist_write", message, page.path)

    async def rewrite(
        self, draft: GistDraft, page: WikiPage, failing: list[str], role: Role
    ) -> GistDraft:
        """Rewrites `draft` so that every sentence states what `page` says.

        Args:
            draft: The gist whose sentences failed the check.
            page: The page the gist remembers.
            failing: The sentences the page leaves unsupported.
            role: The role the query runs and is metered under.

        Returns:
            The rewritten draft.
        """
        unsupported = "\n".join(f"- {sentence}" for sentence in failing)
        message = (
            "A check against the page found these sentences of your gist unsupported:\n"
            f"{unsupported}\n\nYour gist:\n{draft.model_dump_json()}\n\n"
            "Rewrite the gist so that every sentence states something the page says, keeping "
            "every supported sentence.\n\n"
            f"{GistWriter.material(page)}"
        )
        return await self._ask(role, "low", "gist_write", message, page.path)

    async def revise(
        self, gist: Memory, page: WikiPage, works: list[Memory], role: Role
    ) -> GistDraft:
        """Revises the concept gist `gist` as a delta from the work gists that bear on it.

        Args:
            gist: The active gist of the concept page.
            page: The concept page.
            works: The work gists new or revised since the concept gist's last revision.
            role: The role the query runs and is metered under.

        Returns:
            The revised draft.
        """
        recent = "\n".join(f"- {work.attrs['title']}: {work.text}" for work in works)
        current = GistDraft(
            text=gist.text,
            cues=gist.attrs["cues"],
            relation=gist.attrs["relation"],
            concept_slugs=gist.attrs["concept_slugs"],
        )
        message = (
            f"The concept gist:\n{current.model_dump_json()}\n\n"
            f"Work gists new or revised since it was last revised:\n{recent}\n\n"
            f"{GistWriter.material(page)}"
        )
        return await self._ask(role, "medium", "gist_revise", message, page.path)

    @staticmethod
    def material(page: WikiPage) -> str:
        """Returns the page as quoted material: path, title, authors, year, level and text."""
        authors = "; ".join(page.authors) or "unknown"
        year = "unknown" if page.year is None else page.year
        level = "concept" if page.level == "concept" else "work"
        return (
            f"Page: {page.path}\nTitle: {page.title}\nAuthors: {authors}\nYear: {year}\n"
            f"Level: {level}\nLinks: {', '.join(page.links) or 'none'}\n\n"
            f"Page text:\n{page.text}"
        )

    async def _ask(
        self, role: Role, effort: Effort, prompt: str, message: str, job_id: str
    ) -> GistDraft:
        system_prompt = self._prompts.file(prompt)
        cwd = system_prompt.parents[1] / role
        cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            role,
            effort,
            job_id,
            system_prompt=system_prompt,
            cwd=cwd,
            max_turns=1,
            max_budget_usd=self._max_budget_usd,
            stateless=True,
        )
        try:
            text, _ = await session.text(message)
        finally:
            await session.close()
        return JsonReply.parse(text, GistDraft)


def _slug(gist: Memory) -> str:
    return gist.attrs["page"].rsplit("/", 1)[-1].removesuffix(".md")
