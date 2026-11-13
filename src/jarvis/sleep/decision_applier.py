from loguru import logger

from jarvis.contracts import MemoryOp
from jarvis.sleep.contested_draft import BATCH_PREFIX, ContestedDraft, Draft
from jarvis.sleep.memory_op_builder import MemoryOpBuilder
from jarvis.sleep.op_decision import OpDecision


class DecisionApplier:
    """Applies the ops query's decisions: one per candidate, one per target, batch merges."""

    def apply(
        self,
        decisions: list[OpDecision],
        contested: list[ContestedDraft],
        drafts: list[Draft],
        unconditional: list[int],
        turn_sources: dict[str, str],
    ) -> tuple[list[MemoryOp], list[MemoryOp]]:
        """Applies the second query's decisions and returns the stored ops and the add ops.

        A batch draft target takes `update` as its merged text and `archive` as a removal; the
        candidate leaves the batch either way. A stored target follows `_decided`. Every draft
        left in the batch becomes one add op with its final text.

        Args:
            decisions: The second query's decisions, in reply order.
            contested: The candidates the query judged.
            drafts: The pass's drafts, which the batch ids index.
            unconditional: The indices of the drafts with no candidate, which stay adds.
            turn_sources: The source of each turn.
        """
        kept = set(unconditional)
        removed: set[int] = set()
        texts: dict[int, str] = {}
        ops: list[MemoryOp] = []
        for decision in self._one_per_candidate(decisions):
            if not 0 <= decision.candidate_index < len(contested):
                logger.warning(
                    "Sleep decision names absent candidate {}", decision.candidate_index
                )
                continue
            candidate = contested[decision.candidate_index]
            if decision.op == "add":
                kept.add(candidate.index)
                continue
            if decision.op == "none":
                continue
            target = self._batch_target(decision, candidate)
            if target is not None:
                if decision.op == "update":
                    texts[target] = decision.text or candidate.draft.text
                else:
                    removed.add(target)
                continue
            op = self._decided(decision, candidate, turn_sources)
            if op is not None:
                ops.append(op)
        adds = [
            MemoryOpBuilder.added(drafts[index], turn_sources, texts.get(index))
            for index in sorted(kept - removed)
        ]
        return ops, adds

    def one_per_target(self, ops: list[MemoryOp]) -> list[MemoryOp]:
        """Returns the ops with the first op naming a target and every targetless op kept."""
        kept = []
        targets = set()
        for op in ops:
            if op.target_id in targets:
                logger.warning(
                    "Sleep decision {} of {} dropped; an earlier decision targets it",
                    op.op,
                    op.target_id,
                )
                continue
            if op.target_id is not None:
                targets.add(op.target_id)
            kept.append(op)
        return kept

    def _decided(
        self, decision: OpDecision, candidate: ContestedDraft, turn_sources: dict[str, str]
    ) -> MemoryOp | None:
        targets = {memory.id: memory for memory in candidate.stored}
        if decision.target_id not in targets:
            logger.warning(
                "Sleep decision targets {}, outside the neighbours of candidate {}",
                decision.target_id,
                candidate.index,
            )
            return None
        if decision.op == "archive":
            return MemoryOpBuilder.archived(candidate.draft, decision.target_id)
        return MemoryOpBuilder.updated(
            candidate.draft,
            targets[decision.target_id],
            decision.text or candidate.draft.text,
            turn_sources,
        )

    def _batch_target(self, decision: OpDecision, candidate: ContestedDraft) -> int | None:
        if decision.target_id is None or not decision.target_id.startswith(BATCH_PREFIX):
            return None
        try:
            index = int(decision.target_id.removeprefix(BATCH_PREFIX))
        except ValueError:
            logger.warning("Sleep decision names malformed draft {}", decision.target_id)
            return None
        if index in candidate.batch:
            return index
        logger.warning(
            "Sleep decision targets {}, outside the neighbours of candidate {}",
            decision.target_id,
            candidate.index,
        )
        return None

    def _one_per_candidate(self, decisions: list[OpDecision]) -> list[OpDecision]:
        kept = []
        candidates = set()
        for decision in decisions:
            if decision.candidate_index in candidates:
                logger.warning(
                    "Sleep decision {} of candidate {} dropped; an earlier decision names it",
                    decision.op,
                    decision.candidate_index,
                )
                continue
            candidates.add(decision.candidate_index)
            kept.append(decision)
        return kept
