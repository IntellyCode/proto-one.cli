import numpy as np

from jarvis.memory import MemoryStore
from jarvis.sleep.contested_draft import ContestedDraft, Draft
from jarvis.sleep.memory_op_builder import MemoryOpBuilder

NEIGHBOURS = 10
MIN_COSINE = 0.8


class ContestSelector:
    """Splits a pass's drafts into contested candidates and unconditional adds.

    Args:
        store: The memory store, whose retriever finds each draft's stored neighbours.
    """

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    async def select(self, drafts: list[Draft]) -> tuple[list[ContestedDraft], list[int]]:
        """Returns the drafts with a neighbour or an earlier draft, and the rest by index.

        Args:
            drafts: The pass's fact and stance drafts, in reply order.

        Returns:
            The contested drafts, and the indices of the drafts that go straight to an add op.
        """
        vectors = (
            await self._store.embedder.documents([draft.text for draft in drafts])
            if drafts
            else np.empty((0, 0), dtype=np.float32)
        )
        batch = _batch_neighbours(drafts, vectors)
        pairs = []
        for draft in drafts:
            near = await self._store.retriever.neighbours(
                draft.text, MemoryOpBuilder.kind(draft), NEIGHBOURS, MIN_COSINE
            )
            pairs.append((draft, [memory for memory, _ in near]))
        contested = [
            ContestedDraft(index, draft, near, batch[index])
            for index, (draft, near) in enumerate(pairs)
            if near or batch[index]
        ]
        unconditional = [
            index for index, (_, near) in enumerate(pairs) if not near and not batch[index]
        ]
        return contested, unconditional


def _batch_neighbours(drafts: list[Draft], vectors: np.ndarray) -> dict[int, list[int]]:
    """Returns, per draft, the earlier drafts of the same kind within cosine `MIN_COSINE`."""
    near: dict[int, list[int]] = {}
    for index, draft in enumerate(drafts):
        scored = [
            (_cosine(vectors[earlier], vectors[index]), earlier)
            for earlier in range(index)
            if MemoryOpBuilder.kind(drafts[earlier]) == MemoryOpBuilder.kind(draft)
        ]
        scored.sort(reverse=True)
        near[index] = [
            earlier for cosine, earlier in scored[:NEIGHBOURS] if cosine >= MIN_COSINE
        ]
    return near


def _cosine(left: np.ndarray, right: np.ndarray) -> float:
    return float(left @ right / (np.linalg.norm(left) * np.linalg.norm(right)))
