import hashlib
import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import get_args

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.config.character_config import CharacterConfig
from jarvis.contracts import PersonalityVersion, Trait, TraitRevision
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName

LIVE_STAGES = ("seed", "active", "fading")
EXPORTED_STAGES = ["seed", "active", "fading", "retired"]
STAGES = frozenset(get_args(Trait.model_fields["stage"].annotation))
LINE = re.compile(r"^(TR-\S+) \| (\w+) \| (\w+) \| ([0-9.]+) \| \d+ revisions? \| (.*)$")
QUOTA_FAMILIES = {
    "character": ("character",),
    "voice": ("voice",),
    "taste": ("taste_ideas", "taste_writing"),
    "humour": ("humour_finds_funny", "humour_lands"),
    "habit_or_relationship": ("habit", "relationship"),
    "interest": ("interest",),
}


class TraitExport:
    """The owner's view of the traits: `data/personality/traits.md`, read back as hand edits.

    The file holds one line per seed, active, fading or retired trait, `<id> | <family> | <stage>
    | <strength> | <n> revisions | <text>`. A run first compares the file with the text it last
    wrote, kept in `kv['character.export_text']`: each line whose stage, strength or text the owner
    changed becomes a `denis_edit` revision that sets the trait to the edited values, `pinned` and
    origin `denis_edit`, in one new active personality version. The run then writes the file anew.
    """

    def __init__(
        self, store: MemoryStore, owner: OwnerName, config: JarvisConfig, now: Callable[[], float]
    ) -> None:
        self._store = store
        self._path = config.paths.data_dir / "personality" / "traits.md"
        self._config = config.character
        self._owner = owner
        self._now = now

    async def run(self) -> list[TraitRevision]:
        """Applies the owner's edits, rewrites the file, and returns the `denis_edit` revisions."""
        personality = self._store.personality
        traits = {trait.trait_id: trait for trait in await personality.traits(EXPORTED_STAGES)}
        last = await self._store.kv.get("character.export_text")
        before: dict[str, tuple[str, float, str]] = {}
        edits = {}
        if last is not None and self._path.exists() and self._path.read_text() != last:
            before = _parse(last)
            edits = {
                trait_id: fields
                for trait_id, fields in _parse(self._path.read_text()).items()
                if trait_id in traits and trait_id in before and before[trait_id] != fields
            }
        now = self._now()
        versions = await personality.versions()
        active = [version for version in versions if version.status == "active"]
        version_id = f"PV-{len(versions) + 1}"
        before_hash = self.trait_hash(list(traits.values()))
        revisions = []
        for trait_id, (stage, strength, text) in edits.items():
            trait = traits[trait_id]
            old_stage, old_strength, old_text = before[trait_id]
            edited = trait.model_copy(
                update={
                    "stage": stage if stage != old_stage and stage in STAGES else trait.stage,
                    "strength": (
                        min(1.0, max(0.0, strength)) if strength != old_strength else trait.strength
                    ),
                    "text": text if text != old_text else trait.text,
                    "pinned": True,
                    "origin": "denis_edit",
                    "version": trait.version + 1,
                    "updated_ts": now,
                }
            )
            traits[trait_id] = edited
            revisions.append(
                TraitRevision(
                    rev_id=new_id("RV"),
                    trait_id=trait_id,
                    version=edited.version,
                    op="denis_edit",
                    author="denis",
                    model=None,
                    effort=None,
                    reason=f"{self._owner.label} edited this trait in traits.md.",
                    old_text=trait.text,
                    new_text=edited.text,
                    old_strength=trait.strength,
                    new_strength=edited.strength,
                    personality_version=version_id,
                    before_hash=before_hash,
                    ts=now,
                    run_id=None,
                )
            )
            logger.info("Owner edit of {} read from traits.md", trait_id)
        counts = {trait_id: len(await personality.revisions(trait_id)) for trait_id in traits}
        for revision in revisions:
            counts[revision.trait_id] += 1
        text = self._render(list(traits.values()), counts, now)
        async with self._store.pass_scope(None, None, kv={"character.export_text": text}) as scope:
            if revisions:
                await scope.personality.upsert_traits([traits[r.trait_id] for r in revisions])
                await scope.personality.apply_revisions(
                    revisions,
                    PersonalityVersion(
                        version_id=version_id,
                        ts=now,
                        trait_hash=self.trait_hash(list(traits.values())),
                        block_text=self.block(
                            list(traits.values()), self._config, self._owner.label
                        ),
                        rev_ids=[revision.rev_id for revision in revisions],
                        probe_scores={"gate": "owner"},
                        status="active",
                        parent_version=active[-1].version_id if active else None,
                    ),
                )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(text)
        return revisions

    @staticmethod
    def trait_hash(traits: list[Trait]) -> str:
        """Returns the SHA-256 of the id, stage, strength and text of the live traits."""
        rows = sorted(
            (trait.trait_id, trait.stage, round(trait.strength, 2), trait.text)
            for trait in traits
            if trait.stage in LIVE_STAGES
        )
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

    @staticmethod
    def block(traits: list[Trait], config: CharacterConfig, owner: str) -> str:
        """Returns the "## Who I am now" block of the live traits.

        Traits are taken by family quota of `config.prompt.quotas`, strongest first, up to
        `config.prompt.session_items` lines, each `- <id>: <text>` with `(seed)` after a seed's id.
        """
        quotas = config.prompt["quotas"]
        live = sorted(
            (trait for trait in traits if trait.stage in LIVE_STAGES),
            key=lambda trait: -trait.strength,
        )
        chosen = []
        for group, families in QUOTA_FAMILIES.items():
            chosen += [trait for trait in live if trait.family in families][: quotas[group]]
        chosen = sorted(chosen, key=lambda trait: -trait.strength)[: config.prompt["session_items"]]
        lines = [
            f"- {trait.trait_id}{' (seed)' if trait.stage == 'seed' else ''}: {trait.text}"
            for trait in chosen
        ]
        closing = (
            f"Traits describe me; {owner}'s principles below describe what {owner} wants and come "
            "first."
        )
        return "\n".join(["## Who I am now", *lines, closing])

    def _render(self, traits: list[Trait], counts: dict[str, int], now: float) -> str:
        lines = [
            f"# Traits of Jarvis, exported {datetime.fromtimestamp(now):%Y-%m-%d %H:%M}.",
            "# Edit a line's stage, strength or text; Jarvis reads it back as "
            f"{self._owner.label}'s edit and keeps it.",
            "# id | family | stage | strength | history | text",
        ]
        for trait in sorted(traits, key=lambda trait: (trait.family, trait.first_ts)):
            count = counts[trait.trait_id]
            lines.append(
                f"{trait.trait_id} | {trait.family} | {trait.stage} | {trait.strength:.2f} | "
                f"{count} revision{'' if count == 1 else 's'} | {trait.text}"
            )
        return "\n".join(lines) + "\n"


def _parse(text: str) -> dict[str, tuple[str, float, str]]:
    fields = {}
    for line in text.splitlines():
        match = LINE.match(line.strip())
        if match:
            trait_id, _, stage, strength, body = match.groups()
            fields[trait_id] = (stage, float(strength), body.strip())
    return fields
