from loguru import logger

from jarvis.memory.kv_store import KvStore

OWNER_LABEL = "the owner"
NAME_KEY = "owner.name"


class OwnerName:
    """The owner's name: the one reader and writer of `kv`'s `owner.name`.

    `load` reads the stored name and `learn` records a new one. `name`
    is the owner's name, None until it is known, and `label` the name, or "the owner" while it is
    unknown. Every prompt, transcript and line that names the owner reads `label` at its use.
    """

    def __init__(self, kv: KvStore) -> None:
        self._kv = kv
        self.name: str | None = None

    @property
    def label(self) -> str:
        """The owner's name, or "the owner" while it is unknown."""
        return OWNER_LABEL if self.name is None else self.name

    async def load(self) -> None:
        """Reads the stored name."""
        self.name = await self._kv.get(NAME_KEY)
        logger.info("Owner's name: {}", self.label)

    async def learn(self, name: str) -> None:
        """Records `name` as the owner's name."""
        await self._kv.set(NAME_KEY, name)
        self.name = name
        logger.debug("Learned the owner's name: name={}", name)
