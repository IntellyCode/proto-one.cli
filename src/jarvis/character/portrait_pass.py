from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from loguru import logger

from jarvis.character.character_seeder import ALL_STAGES
from jarvis.character.portrait_draft import PortraitDraft
from jarvis.config import JarvisConfig
from jarvis.contracts import Injection, SignalLine, SpeechProposal
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.signals.signal_renderer import SignalRenderer

MONTH_S = 31 * 86_400.0
EXPIRES_S = 7 * 86_400.0
SALIENT = 20


class PortraitPass:
    """The monthly self-portrait: one proposal, "how I have changed this month", for the owner.

    It runs on the first Sunday of a local month, once per month (`kv['character.portrait_month']`).
    One Sonnet query at effort medium, role `personality`, reads the month's trait revisions, its
    declines and the `SALIENT` most salient appraisals and returns a `PortraitDraft`. The
    sentences become a deferred proposal of source `heartbeat` and priority 1, whose injection
    asks System 1 to tell the owner, with the month's revision ids as evidence.
    """

    def __init__(
        self,
        store: MemoryStore,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        owner: OwnerName,
        config: JarvisConfig,
        now: Callable[[], float],
    ) -> None:
        self._store = store
        self._gateway = gateway
        self._prompts = prompts
        self._owner = owner
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)
        self._cwd = (config.paths.data_dir / "run" / "personality").resolve()
        self._max_budget_usd = config.character.portrait_budget_usd
        self._now = now

    async def run(self) -> SpeechProposal | None:
        """Writes this month's portrait proposal when it is due, and returns it."""
        now = self._now()
        local = datetime.fromtimestamp(now, self._zone)
        month = f"{local:%Y-%m}"
        if local.weekday() != 6 or local.day > 7:
            return None
        if await self._store.kv.get("character.portrait_month") == month:
            return None
        if not await self._gateway.allows("personality"):
            logger.info("Personality budget spent; the portrait waits")
            return None
        personality = self._store.personality
        traits = {trait.trait_id: trait for trait in await personality.traits(ALL_STAGES)}
        revisions = [
            revision
            for trait_id in traits
            for revision in await personality.revisions(trait_id)
            if revision.ts >= now - MONTH_S
        ]
        salient = sorted(
            await personality.appraisals(now - MONTH_S),
            key=lambda appraisal: (-appraisal.salience, -appraisal.weight),
        )[:SALIENT]
        revision_lines = [
            SignalLine(
                tag="Context",
                label=None,
                text=f"Trait revision [{r.rev_id}], {datetime.fromtimestamp(r.ts):%Y-%m-%d} "
                f"{r.op} of {r.trait_id} ({traits[r.trait_id].family}): {r.old_text!r} -> "
                f"{r.new_text!r}. Reason: {r.reason}",
            )
            for r in sorted(revisions, key=lambda revision: revision.ts)
        ]
        appraisal_lines = [
            SignalLine(
                tag="Memory",
                label=None,
                text=f"[{a.appraisal_id}] {a.feeling}, salience {a.salience}: {a.episode} My "
                f"reason: {a.reason}",
            )
            for a in salient
        ]
        text, _ = await self._gateway.ask_once(
            "personality",
            SignalRenderer().render(
                [
                    SignalLine(
                        tag="Context",
                        label=None,
                        text="This month's trait revisions and declines, then my most salient "
                        "appraisals.",
                    ),
                    *revision_lines,
                    *appraisal_lines,
                ]
            ),
            self._prompts.file("personality_portrait"),
            self._cwd,
            self._max_budget_usd,
            effort="medium",
            job_id=f"portrait-{month}",
        )
        draft = JsonReply.parse(text, PortraitDraft)
        proposal = SpeechProposal(
            proposal_id=new_id("Q"),
            source="heartbeat",
            source_ref=f"portrait-{month}",
            priority=1,
            injection=Injection(
                kind="heartbeat",
                lines=[
                    SignalRenderer().render(
                        [
                            SignalLine(
                                tag="Context",
                                label=None,
                                text=f"Tell {self._owner.label}, in your own voice, how you "
                                "have changed this month: " + " ".join(draft.sentences),
                            )
                        ]
                    )
                ],
                source_ref=f"portrait-{month}",
            ),
            evidence_ids=[revision.rev_id for revision in revisions],
            created_ts=now,
            expires_ts=now + EXPIRES_S,
        )
        async with self._store.pass_scope(
            None, None, kv={"character.portrait_month": month}
        ):
            await self._store.proposals.record(proposal, "deferred")
        logger.info("Portrait {} proposed", month)
        logger.debug("Portrait {} proposed: {}", month, proposal.injection.lines[0])
        return proposal
