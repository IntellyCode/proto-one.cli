from loguru import logger

from jarvis.memory.person_store import OWNER, PersonStore

OWNER_LABEL = "the owner"


class OwnerName:
    """The owner's name: the one reader and writer of the name of person `owner`.

    `load` reads the stored name from `PersonStore`, and `learn` records a new name there. `name`
    is the owner's name, None until it is known, and `label` the name, or "the owner" while it is
    unknown. Every prompt, transcript and line that names the owner reads `label` at its use.
    """

    def __init__(self, persons: PersonStore) -> None:
        self._persons = persons
        self.name: str | None = None

    @property
    def label(self) -> str:
        """The owner's name, or "the owner" while it is unknown."""
        return OWNER_LABEL if self.name is None else self.name

    async def load(self) -> None:
        """Reads the owner's name from the stored person `owner`."""
        self.name = (await self._persons.get(OWNER)).name
        logger.info("Owner's name: {}", self.label)

    async def learn(self, name: str) -> None:
        """Records `name` as the owner's name.

        Raises:
            LostWriteError: The owner row holds another name on read-back.
        """
        await self._persons.rename(OWNER, name)
        self.name = name
        logger.debug("Learned the owner's name: name={}", name)
