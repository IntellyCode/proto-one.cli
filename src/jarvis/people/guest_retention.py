from loguru import logger

from jarvis.config.people_config import PeopleConfig
from jarvis.memory.person_store import PersonStore
from jarvis.people.voice_gallery import VoiceGallery

DAY_S = 86400.0


class GuestRetention:
    """Deletes the permanent guests nobody spoke with for `guest_retention_days`.

    A guest is a person with a guest number, named or not, silent since the later of its
    `created_ts` and its `last_spoken_ts`. A deletion removes the person, its names and its
    profile.
    """

    def __init__(self, persons: PersonStore, gallery: VoiceGallery, config: PeopleConfig) -> None:
        self._persons = persons
        self._gallery = gallery
        self._horizon_s = config.guest_retention_days * DAY_S

    async def run(self, now: float) -> list[str]:
        """Deletes the guests silent since `guest_retention_days` before `now`.

        Returns:
            The ids of the deleted guests.
        """
        expired = [
            person.person_id
            for person in await self._persons.persons()
            if person.guest_number is not None
            and max(person.created_ts, person.last_spoken_ts or 0.0) < now - self._horizon_s
        ]
        for person_id in expired:
            await self._gallery.forget(person_id)
            await self._persons.delete(person_id)
        logger.info("Guest retention deleted {} guests", len(expired))
        return expired
