import hashlib
from collections.abc import Callable
from typing import get_args

from loguru import logger

from jarvis.character.trait_export import TraitExport
from jarvis.config import JarvisConfig
from jarvis.contracts import PersonalityVersion, Trait, TraitRevision
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.core_character import CoreCharacter
from jarvis.sleep.sentence_checker import SentenceCheck

ALL_STAGES = list(get_args(Trait.model_fields["stage"].annotation))


class CharacterSeeder:
    """Seeds the character layer from the seed section of `core.md`, and re-seeds on its change.

    With no trait stored, each sentence of the section becomes one trait of family `character`,
    stage `seed`, origin `seed_core` and strength `seed_strength`, with a `create` revision by
    `personality:seed`, in version `PV-1` as `active`. The section's SHA-256 is kept in
    `kv['character.seed_sha256']`. When the section's hash differs from the stored one, the seed
    traits in creation order take the new sentences in order: a changed sentence rewords its
    seed, a surplus seed retires, a surplus sentence adds a seed, each as a `denis_edit` revision
    in one new active version. `core.md` is only read.
    """

    def __init__(
        self,
        store: MemoryStore,
        core: CoreCharacter,
        owner: OwnerName,
        config: JarvisConfig,
        now: Callable[[], float],
    ) -> None:
        self._store = store
        self._core = core
        self._config = config.character
        self._owner = owner
        self._now = now

    async def seed(self) -> PersonalityVersion | None:
        """Seeds or re-seeds the traits and returns the version written, or None."""
        section = self._core.section(self._config.seed_section)
        sha = hashlib.sha256(section.encode()).hexdigest()
        sentences = [" ".join(sentence.split()) for sentence in SentenceCheck.split(section)]
        personality = self._store.personality
        traits = await personality.traits(ALL_STAGES)
        if traits and await self._store.kv.get("character.seed_sha256") == sha:
            return None
        now = self._now()
        versions = await personality.versions()
        version_id = f"PV-{len(versions) + 1}"
        before_hash = TraitExport.trait_hash(traits)
        if traits:
            changed, revisions = self._reseed(traits, sentences, version_id, before_hash, now)
            op = "re-seeded"
        else:
            changed = [self._trait(sentence, now) for sentence in sentences]
            revisions = [
                self._revision(trait, None, "create", "personality:seed", version_id, before_hash)
                for trait in changed
            ]
            op = "seeded"
        version = None
        if revisions:
            by_id = {trait.trait_id: trait for trait in traits} | {t.trait_id: t for t in changed}
            active = [v for v in versions if v.status == "active"]
            version = PersonalityVersion(
                version_id=version_id,
                ts=now,
                trait_hash=TraitExport.trait_hash(list(by_id.values())),
                block_text=TraitExport.block(
                    list(by_id.values()), self._config, self._owner.label
                ),
                rev_ids=[revision.rev_id for revision in revisions],
                probe_scores=None if not traits else {"gate": "owner"},
                status="active",
                parent_version=active[-1].version_id if active else None,
            )
        async with self._store.pass_scope(
            None, None, kv={"character.seed_sha256": sha}
        ) as scope:
            if version is not None:
                await scope.personality.upsert_traits(changed)
                await scope.personality.apply_revisions(revisions, version)
        logger.info("Character {} from {}: {} revisions", op, self._config.seed_section,
                    len(revisions))
        return version

    def _reseed(
        self,
        traits: list[Trait],
        sentences: list[str],
        version_id: str,
        before_hash: str,
        now: float,
    ) -> tuple[list[Trait], list[TraitRevision]]:
        seeds = sorted(
            (t for t in traits if t.origin == "seed_core" and t.stage == "seed"),
            key=lambda trait: trait.created_ts,
        )
        changed, revisions = [], []
        for index in range(max(len(seeds), len(sentences))):
            if index >= len(seeds):
                trait = self._trait(sentences[index], now)
                old = None
            elif index >= len(sentences):
                old = seeds[index]
                trait = old.model_copy(
                    update={"stage": "retired", "version": old.version + 1, "updated_ts": now}
                )
            elif seeds[index].text != sentences[index]:
                old = seeds[index]
                trait = old.model_copy(
                    update={"text": sentences[index], "version": old.version + 1, "updated_ts": now}
                )
            else:
                continue
            changed.append(trait)
            revisions.append(
                self._revision(trait, old, "denis_edit", "denis", version_id, before_hash)
            )
        return changed, revisions

    def _trait(self, sentence: str, now: float) -> Trait:
        return Trait(
            trait_id=new_id("TR"),
            family="character",
            text=sentence,
            example=None,
            strength=self._config.seed_strength,
            stage="seed",
            origin="seed_core",
            version=1,
            first_ts=now,
            last_support_ts=None,
            cooldown_until=None,
            lp_score=None,
            attempts=None,
            landed=None,
            created_ts=now,
            updated_ts=now,
        )

    def _revision(
        self,
        trait: Trait,
        old: Trait | None,
        op: str,
        author: str,
        version_id: str,
        before_hash: str,
    ) -> TraitRevision:
        reason = (
            f"Seeded from the {self._config.seed_section} section of core.md."
            if op == "create"
            else f"{self._owner.label} changed the {self._config.seed_section} section of core.md."
        )
        return TraitRevision(
            rev_id=new_id("RV"),
            trait_id=trait.trait_id,
            version=trait.version,
            op=op,
            author=author,
            model=None,
            effort=None,
            reason=reason,
            old_text=None if old is None else old.text,
            new_text=trait.text,
            old_strength=None if old is None else old.strength,
            new_strength=trait.strength,
            personality_version=version_id,
            before_hash=before_hash,
            ts=trait.updated_ts,
            run_id=None,
        )
