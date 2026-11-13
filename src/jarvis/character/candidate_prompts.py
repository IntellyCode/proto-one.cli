import json
from datetime import datetime

from jarvis.character.consistency_check import DUEL_FAMILIES
from jarvis.character.taste_duel import Pair
from jarvis.character.trait_export import LIVE_STAGES
from jarvis.config.character_config import CharacterConfig
from jarvis.contracts import Appraisal, SignalLine, Trait, TraitRevision
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.core_character import CoreCharacter
from jarvis.signals.signal_renderer import SignalRenderer

BTL_EXTREMES = 10
REPLY_FORMAT = (
    'Reply with exactly one JSON object: {"trait_id": "<id>", "recognise": "like" | "dislike" | '
    '"neither", "op": "adopt" | "reword" | "strengthen" | "weaken" | "merge" | "split" | '
    '"decline", "text": "<the trait in my own words>" | null, "example": "<one example>" | null, '
    '"reason": "<one or two sentences quoting the record>", "target_id": "<id>" | null, '
    '"split_text": "<second trait>" | null, "scope_tags": [], "predictions": {"P1": "A"}}.'
)


class CandidatePrompts:
    """Renders the text of the character pass's decision queries.

    `header` renders the shared header of the first query: the constitution, every live trait,
    the duel extremes and the humour landing table. `candidate` renders one due candidate's
    block: its record, its cited appraisals, its revision history and, for a new trait of a duel
    family, the held-out pairs. `appraisal_lines` renders the cited appraisals of one trait.

    Args:
        store: The memory store holding the duel and humour records.
        core: The fixed character sheet.
        config: The character layer's settings.
        owner: The owner's name.
    """

    def __init__(
        self,
        store: MemoryStore,
        core: CoreCharacter,
        config: CharacterConfig,
        owner: OwnerName,
    ) -> None:
        self._store = store
        self._core = core
        self._config = config
        self._owner = owner

    async def header(self, traits: dict[str, Trait]) -> str:
        """Returns the shared header of the first decision query."""
        trait_lines = [
            SignalLine(
                tag="Context",
                label=None,
                text=f"My trait [{t.trait_id}], {t.family} ({t.stage}, strength "
                f"{t.strength:.2f}): {t.text}",
            )
            for t in traits.values()
            if t.stage in LIVE_STAGES
        ]
        btl = json.loads(await self._store.kv.get("character.btl") or "{}")
        ranked = sorted(btl.get("items", {}).items(), key=lambda item: -item[1])
        labels = btl.get("labels", {})
        top = _ranked(ranked[:BTL_EXTREMES], labels)
        bottom = _ranked(ranked[::-1][:BTL_EXTREMES], labels)
        humour = json.loads(await self._store.kv.get("character.humour") or "{}")
        humour_lines = [
            f"  {kind}: landed {row['landed']}, missed {row['missed']}, {row['sessions']} sessions"
            for kind, row in humour.items()
        ]
        constitution = self._core.sections(self._config.constitution_sections)
        return SignalRenderer().render(
            [
                SignalLine(
                    tag="Core",
                    label=None,
                    text=f"Constitution, fixed; my traits sit below it:\n{constitution}",
                ),
                *trait_lines,
                SignalLine(tag="Context", label=None, text=f"Duel items I preferred most:\n{top}"),
                SignalLine(
                    tag="Context", label=None, text=f"Duel items I preferred least:\n{bottom}"
                ),
                SignalLine(
                    tag="Context",
                    label=None,
                    text=f"Humour with {self._owner.label}, per type:\n"
                    f"{chr(10).join(humour_lines) or '  none'}",
                ),
            ]
        )

    def candidate(
        self,
        trait: Trait,
        appraisals: dict[str, Appraisal],
        history: list[TraitRevision],
        pairs: list[Pair],
    ) -> str:
        """Returns the decision query's block for `trait`."""
        if trait.stage == "candidate":
            head = (
                f"Candidate {trait.trait_id}, new in family {trait.family}. The direction so far, "
                f"in my own earlier words: {trait.text}"
            )
        else:
            head = (
                f"Candidate {trait.trait_id}, my {trait.stage} trait in family {trait.family} at "
                f"strength {trait.strength:.2f}: {trait.text}"
            )
        lines = [
            SignalLine(tag="Context", label=None, text=head),
            SignalLine(
                tag="Context",
                label=None,
                text=f"Pressure {trait.pressure:+.2f} from {len(trait.appraisal_ids)} supporting "
                f"and {len(trait.counter_ids)} counter appraisals over {trait.n_sessions} "
                "sessions.",
            ),
            *(
                SignalLine(tag="Memory", label=None, text=f"Supporting appraisal {text}")
                for text in self.appraisal_lines(trait.appraisal_ids, appraisals)
            ),
            *(
                SignalLine(tag="Memory", label=None, text=f"Counter appraisal {text}")
                for text in self.appraisal_lines(trait.counter_ids, appraisals)
            ),
            *(
                SignalLine(
                    tag="Context",
                    label=None,
                    text=f"History of this trait, {datetime.fromtimestamp(r.ts):%Y-%m-%d} "
                    f"{r.op} by {r.author}: {r.reason}"
                    + (f" ({r.old_text!r} -> {r.new_text!r})" if r.old_text != r.new_text else ""),
                )
                for r in history
            ),
        ]
        if trait.stage == "candidate" and trait.family in DUEL_FAMILIES and pairs:
            lines += [
                SignalLine(
                    tag="Context",
                    label=None,
                    text=f"Held-out pair [P{n}]; if I adopt, I predict which item the trait "
                    f"prefers.\nA: {a.text}\nB: {b.text}",
                )
                for n, (a, b) in enumerate(pairs, 1)
            ]
        lines.append(SignalLine(tag="Context", label=None, text=REPLY_FORMAT))
        return SignalRenderer().render(lines)

    @staticmethod
    def appraisal_lines(ids: list[str], appraisals: dict[str, Appraisal]) -> list[str]:
        """Returns one line for each of `ids` that names a stored appraisal."""
        lines = []
        for appraisal_id in ids:
            appraisal = appraisals.get(appraisal_id)
            if appraisal is None:
                continue
            elegance = "" if appraisal.elegance is None else f", elegance {appraisal.elegance:+d}"
            quote = f' Quote: "{appraisal.quote}".' if appraisal.quote else ""
            lines.append(
                f"[{appraisal_id}] {datetime.fromtimestamp(appraisal.ts):%Y-%m-%d} "
                f"{appraisal.source_kind}: {appraisal.episode}{quote} Feeling {appraisal.feeling}"
                f"{elegance}. My reason then: {appraisal.reason}"
            )
        return lines


def _ranked(items: list[tuple[str, float]], labels: dict[str, str]) -> str:
    lines = [f"  {score:+.2f} {labels.get(item_id, item_id)}" for item_id, score in items]
    return "\n".join(lines) or "  none"
