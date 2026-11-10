import itertools
import json
import random
from collections.abc import Callable

from loguru import logger

from jarvis.character import bradley_terry
from jarvis.character.appraise_pass import LIVE_STAGES, SALIENCE_FACTOR, AppraisePass
from jarvis.character.concern_list import ConcernList
from jarvis.character.duel_batch import DuelBatch
from jarvis.config import JarvisConfig
from jarvis.contracts import Appraisal, Memory, SignalLine
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.signals.signal_renderer import SignalRenderer

PAIRS = 8
WINDOW_DAYS = 14
OUTCOME_DAYS = 120
ITEM_KINDS = ["gist", "stance"]
LABEL_CHARS = 120
DAY_S = 86_400.0

type Pair = tuple[Memory, Memory]


def _excluded(memory: Memory, flagged: set[str]) -> bool:
    return bool(memory.attrs.get("flagged")) or (
        memory.kind == "stance"
        and bool(set(memory.attrs.get("evidence_refs", [])) & flagged)
    )


class TasteDuel:
    """The daily taste duel: Claude chooses between pairs of items it read or discussed.

    The items are the active `gist` and `stance` memories, leaving out flagged memories and a
    stance citing one. One Sonnet query at effort low, role
    `personality`, lists the items and every pair in both orders, shuffled, and returns a
    `DuelBatch`. A pair has a winner only when both orders choose the same item. The daily run
    draws `PAIRS` pairs from items of the last `WINDOW_DAYS` days and stores, for each pair with a
    winner, the appraisal Claude wrote for one of its comparisons as a `taste_duel` appraisal of
    weight `source_weight.taste_duel` times the salience factor. The outcomes of the last
    `OUTCOME_DAYS` days live in `kv['character.duel_outcomes']`; their Bradley-Terry scores per
    item and per feature tag, with item labels, live in `kv['character.btl']`.
    """

    def __init__(
        self,
        store: MemoryStore,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        concerns: ConcernList,
        config: JarvisConfig,
        rng: random.Random,
        now: Callable[[], float],
    ):
        self._store = store
        self._gateway = gateway
        self._prompts = prompts
        self._concerns = concerns
        self._weight = config.character.appraisal["source_weight"]["taste_duel"]
        self._model = config.claude.roles["personality"]
        self._max_budget_usd = config.character.duel_budget_usd
        self._cwd = (config.paths.data_dir / "run" / "personality").resolve()
        self._rng = rng
        self._now = now

    async def items(self, window_days: float | None) -> list[Memory]:
        """Returns the duel items created in the last `window_days` days, or all when None.

        Flagged memories and a stance whose evidence cites a flagged memory stay out.
        """
        since = 0.0 if window_days is None else self._now() - window_days * DAY_S
        flagged = await self._store.memories.flagged_ids()
        return [
            memory
            for memory in await self._store.memories.by_kind(ITEM_KINDS)
            if memory.created_ts >= since and not _excluded(memory, flagged)
        ]

    async def choose(
        self, pairs: list[Pair], job_id: str, appraise: bool
    ) -> tuple[list[str | None], DuelBatch, list[list[str]]]:
        """Asks every pair in both orders in one query.

        Args:
            pairs: The pairs of items.
            job_id: The job the query is metered under.
            appraise: Whether the reply carries one appraisal per pair with a preference.

        Returns:
            Per pair the id of the item both orders chose, or None; the reply with its tags keyed
            by memory id; per pair its two comparison ids in the order they were asked.
        """
        items = list({memory.id: memory for pair in pairs for memory in pair}.values())
        labels = {memory.id: f"I{n}" for n, memory in enumerate(items, 1)}
        orders = [(k, a, b) for k, (a, b) in enumerate(pairs)]
        orders += [(k, b, a) for k, (a, b) in enumerate(pairs)]
        self._rng.shuffle(orders)
        comparisons = [
            (f"c{n}", k, first, second) for n, (k, first, second) in enumerate(orders, 1)
        ]
        asked: list[list[str]] = [[] for _ in pairs]
        for comparison_id, k, _, _ in comparisons:
            asked[k].append(comparison_id)
        item_lines = [
            SignalLine(tag="Context", label=None, text=f"Item [{labels[memory.id]}]: {memory.text}")
            for memory in items
        ]
        comparison_lines = [
            SignalLine(
                tag="Context",
                label=None,
                text=f"Comparison {comparison_id}: A is {labels[first.id]}, B is "
                f"{labels[second.id]}",
            )
            for comparison_id, _, first, second in comparisons
        ]
        instruction = (
            "Write one appraisal for each pair where you prefer one item, with `source_ref` the "
            "first comparison id that asks that pair."
            if appraise
            else "Leave `appraisals` empty."
        )
        text, _ = await self._gateway.ask_once(
            "personality",
            SignalRenderer().render(
                [
                    SignalLine(
                        tag="Context",
                        label=None,
                        text=f"My concerns:\n{await self._concerns.render()}",
                    ),
                    *item_lines,
                    *comparison_lines,
                    SignalLine(tag="Context", label=None, text=instruction),
                ]
            ),
            self._prompts.file("personality_duel"),
            self._cwd,
            self._max_budget_usd,
            effort="low",
            job_id=job_id,
        )
        batch = JsonReply.parse(text, DuelBatch)
        by_label = {label: memory_id for memory_id, label in labels.items()}
        batch = batch.model_copy(
            update={
                "tags": {
                    by_label[label]: tags for label, tags in batch.tags.items() if label in by_label
                }
            }
        )
        side = {
            comparison_id: (first.id, second.id) for comparison_id, _, first, second in comparisons
        }
        winners: list[str | None] = []
        for ids in asked:
            chosen = {
                side[comparison_id][0 if batch.choices[comparison_id] == "A" else 1]
                for comparison_id in ids
                if comparison_id in batch.choices
            }
            both = all(comparison_id in batch.choices for comparison_id in ids)
            winners.append(chosen.pop() if both and len(chosen) == 1 else None)
        return winners, batch, asked

    async def run(self):
        """Runs the daily duel and commits its appraisals and scores in one `pass_scope`."""
        if not await self._gateway.allows("personality"):
            logger.info("Personality budget spent; the taste duel waits")
            return
        items = await self.items(WINDOW_DAYS)
        if len(items) < 2:
            logger.info("Taste duel skipped: {} items in the last {} days", len(items), WINDOW_DAYS)
            return
        candidates = list(itertools.combinations(items, 2))
        pairs = self._rng.sample(candidates, min(PAIRS, len(candidates)))
        job_id = new_id("D")
        winners, batch, asked = await self.choose(pairs, job_id, appraise=True)
        concerns = await self._concerns.concerns()
        live = {
            trait.trait_id: trait.family
            for trait in await self._store.personality.traits(LIVE_STAGES)
        }
        now = self._now()
        appraisals: list[Appraisal] = []
        outcomes = json.loads(await self._store.kv.get("character.duel_outcomes") or "[]")
        for (a, b), winner, ids in zip(pairs, winners, asked, strict=True):
            if winner is None:
                continue
            loser = b if winner == a.id else a
            won = a if winner == a.id else b
            outcomes.append(
                {
                    "ts": now,
                    "winner": won.id,
                    "loser": loser.id,
                    "winner_label": won.text[:LABEL_CHARS],
                    "loser_label": loser.text[:LABEL_CHARS],
                    "winner_tags": batch.tags.get(won.id, []),
                    "loser_tags": batch.tags.get(loser.id, []),
                }
            )
            draft = next((d for d in batch.appraisals if d.source_ref in ids), None)
            if draft is None:
                continue
            cleaned = AppraisePass.validated(
                draft, f"{a.text}\n{b.text}", concerns, live
            )
            if cleaned is None:
                logger.warning("Duel appraisal of {} failed validation", draft.source_ref)
                continue
            appraisals.append(
                Appraisal(
                    **cleaned.model_dump(
                        exclude={"humour_type", "source_ref", "prediction_id", "prediction_outcome"}
                    ),
                    appraisal_id=new_id("A"),
                    ts=now,
                    source_kind="taste_duel",
                    source_ref=new_id("D"),
                    conversation_id=None,
                    prediction_id=None,
                    prediction_outcome=None,
                    signal_ids=[],
                    weight=self._weight * SALIENCE_FACTOR[cleaned.salience],
                    model=self._model,
                    effort="low",
                    run_id=job_id,
                )
            )
        outcomes = [o for o in outcomes if o["ts"] >= now - OUTCOME_DAYS * DAY_S]
        labels = {}
        for outcome in outcomes:
            labels[outcome["winner"]] = outcome["winner_label"]
            labels[outcome["loser"]] = outcome["loser_label"]
        scores = {
            "items": bradley_terry.fit([(o["winner"], o["loser"]) for o in outcomes]),
            "tags": bradley_terry.fit(
                [
                    (won, lost)
                    for o in outcomes
                    for won in o["winner_tags"]
                    for lost in o["loser_tags"]
                    if won != lost
                ]
            ),
            "labels": labels,
        }
        kv = {"character.duel_outcomes": json.dumps(outcomes), "character.btl": json.dumps(scores)}
        async with self._store.pass_scope(None, None, kv=kv) as scope:
            await scope.personality.append_appraisals(appraisals)
        logger.info(
            "Taste duel {}: {} of {} pairs decided, {} appraisals",
            job_id,
            sum(winner is not None for winner in winners),
            len(pairs),
            len(appraisals),
        )
