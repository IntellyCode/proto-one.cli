from collections import Counter

import numpy as np

from jarvis.config.character_config import CharacterConfig
from jarvis.contracts import Trait
from jarvis.memory.embedder import Embedder
from jarvis.memory.personality_store import PersonalityStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.self_model_block import SelfModelBlock

STAGES = ["seed", "active"]

QUOTA_GROUPS = {
    "character": "character",
    "voice": "voice",
    "taste_ideas": "taste",
    "taste_writing": "taste",
    "humour_finds_funny": "humour",
    "humour_lands": "humour",
    "habit": "habit_or_relationship",
    "relationship": "habit_or_relationship",
    "interest": "interest",
}


class CharacterBlock:
    """The evolving character layer as first-person prompt lines, read-only over the traits.

    The traits in play are those at stage `seed` or `active`. Each renders as one line with its id,
    `- <id>: <text>`, a seed as `- <id> (seed): <text>`. Budgets count 4 characters per token.
    Trait vectors are embedded once per trait text.
    """

    def __init__(
        self,
        store: PersonalityStore,
        embedder: Embedder,
        config: CharacterConfig,
        owner: OwnerName,
    ):
        prompt = config.prompt
        self._store = store
        self._embedder = embedder
        self._session_items = prompt["session_items"]
        self._session_chars = 4 * prompt["session_tokens"]
        self._quotas = prompt["quotas"]
        self._turn_items = prompt["turn_items"]
        self._turn_chars = 4 * prompt["turn_tokens"]
        self._turn_cosine = prompt["turn_cosine"]
        self._refresh_every = prompt["refresh_every_turns"]
        self._refresh_items = prompt["refresh_items"]
        self._owner = owner
        self._vectors: dict[str, np.ndarray] = {}

    async def for_session(self) -> SelfModelBlock:
        """Returns the lines of "## Who I am now", closed by the line that puts principles first.

        Each quota group (character; taste; humour; habit or relationship; interest) contributes
        its strongest traits up to its quota. The chosen traits follow in strength order, at most
        `session_items` lines, with the closing line within `session_tokens`. The block is empty
        when no trait is in play.
        """
        taken: Counter[str] = Counter()
        chosen = []
        for trait in _strongest(await self._store.traits(STAGES)):
            group = QUOTA_GROUPS[trait.family]
            if taken[group] < self._quotas[group]:
                taken[group] += 1
                chosen.append(trait)
        owner = self._owner.label
        closing = (
            f"Traits describe me; {owner}'s principles below describe what {owner} wants and come "
            "first."
        )
        block = _block(chosen[: self._session_items], self._session_chars - len(closing))
        if not block.ids:
            return block
        return SelfModelBlock(text=f"{block.text}\n{closing}", ids=block.ids)

    async def for_turn(
        self, text: str, tags: list[str], exclude: set[str], turn_index: int
    ) -> SelfModelBlock:
        """Returns the `[character]` lines of a turn.

        Up to `turn_items` traits within `turn_tokens`, strongest first, whose scope tags meet
        `tags` or whose text embeds at cosine `turn_cosine` or more to `text`, outside `exclude`.
        On every `refresh_every_turns`-th turn the `refresh_items` strongest traits in `exclude`
        follow as a refresh.

        Args:
            text: The text of the turn.
            tags: The scope tags of the turn.
            exclude: The ids already in the session prompt.
            turn_index: The 1-based index of the user turn in its conversation.

        Returns:
            The trait lines, scoped traits first, and their ids.
        """
        traits = await self._store.traits(STAGES)
        outside = [trait for trait in traits if trait.trait_id not in exclude]
        scoped = [trait for trait in outside if set(trait.scope_tags) & set(tags)]
        rest = [trait for trait in outside if not set(trait.scope_tags) & set(tags)]
        close = []
        if rest:
            query = await self._embedder.query(text)
            vectors = await self._documents([trait.text for trait in rest])
            close = [
                trait
                for trait, vector in zip(rest, vectors, strict=True)
                if float(vector @ query) >= self._turn_cosine
            ]
        block = _block(_strongest(scoped + close)[: self._turn_items], self._turn_chars)
        if turn_index % self._refresh_every:
            return block
        session = _strongest([trait for trait in traits if trait.trait_id in exclude])
        refresh = session[: self._refresh_items]
        lines = block.text.splitlines() + [_line(trait) for trait in refresh]
        return SelfModelBlock(
            text="\n".join(lines), ids=block.ids + [trait.trait_id for trait in refresh]
        )

    async def for_task(self, n: int) -> SelfModelBlock:
        """Returns the lines of the `n` strongest `taste_writing` traits, for a worker's voice."""
        traits = await self._store.traits(STAGES)
        writing = [trait for trait in traits if trait.family == "taste_writing"]
        return _block(_strongest(writing)[:n], self._session_chars)

    async def _documents(self, texts: list[str]) -> list[np.ndarray]:
        missing = list(dict.fromkeys(text for text in texts if text not in self._vectors))
        if missing:
            vectors = await self._embedder.documents(missing)
            self._vectors.update(zip(missing, vectors, strict=True))
        return [self._vectors[text] for text in texts]


def _strongest(traits: list[Trait]) -> list[Trait]:
    return sorted(traits, key=lambda trait: -trait.strength)


def _line(trait: Trait) -> str:
    seed = " (seed)" if trait.stage == "seed" else ""
    return f"- {trait.trait_id}{seed}: {trait.text}"


def _block(traits: list[Trait], max_chars: int) -> SelfModelBlock:
    lines = []
    ids = []
    chars = 0
    for trait in traits:
        line = _line(trait)
        chars += len(line) + 1
        if chars > max_chars:
            break
        lines.append(line)
        ids.append(trait.trait_id)
    return SelfModelBlock(text="\n".join(lines), ids=ids)
