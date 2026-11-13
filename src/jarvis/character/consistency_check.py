import itertools
import json
import random

from jarvis.character.taste_duel import Pair, TasteDuel
from jarvis.memory.kv_store import KvStore

PAIRS = 4
MIN_AGREEMENT = 3
DUEL_FAMILIES = frozenset({"taste_ideas", "taste_writing", "humour_finds_funny"})


class ConsistencyCheck:
    """Tests a new trait against fresh duel choices on held-out pairs.

    The held-out pairs are drawn from every duel item, outside the pairs of the stored duel
    outcomes. A trait passes when, of `PAIRS` pairs, at least `MIN_AGREEMENT` are chosen the same
    way in both orders of a fresh duel query and that choice is the item the trait predicts.
    """

    def __init__(self, duel: TasteDuel, kv: KvStore, rng: random.Random) -> None:
        self._duel = duel
        self._kv = kv
        self._rng = rng

    async def pairs(self) -> list[Pair]:
        """Returns up to `PAIRS` held-out pairs."""
        outcomes = json.loads(await self._kv.get("character.duel_outcomes") or "[]")
        dueled = {frozenset((o["winner"], o["loser"])) for o in outcomes}
        candidates = [
            (a, b)
            for a, b in itertools.combinations(await self._duel.items(None), 2)
            if frozenset((a.id, b.id)) not in dueled
        ]
        return self._rng.sample(candidates, min(PAIRS, len(candidates)))

    async def agreement(self, pairs: list[Pair], predicted: list[str | None], job_id: str) -> int:
        """Returns how many `pairs` a fresh duel decides as `predicted`, one item id per pair."""
        winners, _, _ = await self._duel.choose(pairs, job_id, appraise=False)
        return sum(
            winner is not None and winner == prediction
            for winner, prediction in zip(winners, predicted, strict=True)
        )

    @staticmethod
    def passes(agreement: int) -> bool:
        """Returns whether `agreement` reaches `MIN_AGREEMENT`."""
        return agreement >= MIN_AGREEMENT
