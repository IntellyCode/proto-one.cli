import time
from collections.abc import Callable

from loguru import logger

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import Person
from jarvis.ids import new_id
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.people.display import display
from jarvis.people.owner_name import OwnerName
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery


class Enrolment:
    """The guests of the current conversation and the people Jarvis names or forgets.

    Each unassigned track carries a temporary guest `Guest N`, held in memory for the
    conversation alone and numbered after the stored guest numbers and every guest of the
    conversation so far. `introduce` stores a new person under a new name: a person without a
    voice, a temporary guest with its track's voice, or the name of a stored person who has none.
    Until the owner enrols a profile, the conversation's first track is the owner's voice, and
    tracks that `TrackAssigner.merge` joins to it count as the owner's speech; `enrol_owner` gives
    the owner that voice once the track holds `owner_enrol_s` seconds of speech. `merge` follows a
    merge of two tracks. `unplaced` gives a temporary guest without a track to speech taken
    from a person. `end` forgets the temporary guests. `forget_voice` deletes a stored
    person's voice profile and keeps the person. `forget` deletes a stored person with
    its names, profile and lexicon rows; the owner keeps its person row and loses its profile.
    Time comes from `now`.
    """

    def __init__(
        self,
        persons: PersonStore,
        gallery: VoiceGallery,
        tracks: TrackAssigner,
        owner: OwnerName,
        config: PeopleConfig,
        lexicon: LexiconStore,
        database: Database,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._persons = persons
        self._owner = owner
        self._gallery = gallery
        self._tracks = tracks
        self._lexicon = lexicon
        self._database = database
        self._owner_enrol_s = config.owner_enrol_s
        self._now = now
        self._guests: dict[int, Person] = {}
        self._unplaced: list[Person] = []
        self._last_number = 0

    def temporary(self, label: str) -> bool:
        """Returns whether `label` is the label of a temporary guest."""
        guests = [*self._guests.values(), *self._unplaced]
        return any(display(guest) == label for guest in guests)

    async def guest(self, track: int) -> Person:
        """Returns the temporary guest of `track`, giving the track one when it has none."""
        if track not in self._guests:
            self._guests[track] = await self._new_guest()
        return self._guests[track]

    async def unplaced(self) -> Person:
        """Returns a new temporary guest of the conversation that holds no track."""
        guest = await self._new_guest()
        self._unplaced.append(guest)
        return guest

    async def introduce(self, name: str, label: str | None = None) -> Person:
        """Gives the new name `name` to a person and returns that person.

        Without `label`, a new person named `name` is stored without a voice profile. With the
        label of a temporary guest, the guest is stored under `name` with its id and a profile
        from its track's embeddings. With the label of a stored person without a name, that
        person takes `name`, the owner through `OwnerName.learn`.

        Raises:
            ValueError: `name` is a stored person's name, `label` is a named person's label, or
                no voice carries `label`. The message names the call that fits.
        """
        if await self.named(name) is not None:
            raise ValueError(
                f"{name} is already known by that name. When words of {name} were heard under "
                f"another label, call correct_speaker with said_by {name}."
            )
        if label is None:
            person = Person(
                person_id=new_id("PN"),
                name=name,
                guest_number=None,
                created_ts=self._now(),
                last_spoken_ts=None,
            )
            await self._persons.add(person)
        elif self.temporary(label):
            person = await self._store(label, name)
        else:
            person = next(
                (p for p in await self._persons.persons() if display(p) == label), None
            )
            if person is None:
                raise ValueError(f"No voice is labelled {label}.")
            if person.name is not None:
                raise ValueError(
                    f"{label} is a person with a name, and that name stays. When words heard as "
                    f"{label} were someone else's, call introduce with the speaker's name alone "
                    "when they are new to you, then correct_speaker."
                )
            if person.person_id == OWNER:
                await self._owner.learn(name)
            else:
                await self._persons.rename(person.person_id, name)
            person = person.model_copy(update={"name": name})
        logger.info("Introduced {} as person {}", name, person.person_id)
        return person

    def owner_voice(self, track: int) -> bool:
        """Returns whether `track` is the owner's voice awaiting enrolment."""
        return track == 0 and not self._gallery.knows(OWNER)

    async def enrol_owner(self) -> bool:
        """Enrols the first track as the owner's voice once it holds `owner_enrol_s` seconds.

        Returns:
            Whether the track enrolled.
        """
        seconds = self._tracks.seconds(0)
        if seconds < self._owner_enrol_s:
            return False
        await self._gallery.enrol(OWNER, self._tracks.embeddings(0))
        logger.info("Enrolled the first track, {:.1f} s of speech, as the owner", seconds)
        return True

    def merge(self, kept: int, removed: int) -> None:
        """Follows the merge of track `removed` into track `kept`.

        The temporary guest of `removed` leaves, and the guests of later tracks move down by one
        index with their tracks.
        """
        self._guests.pop(removed, None)
        self._guests = {
            track - 1 if track > removed else track: guest
            for track, guest in self._guests.items()
        }
        logger.info("Merged track {} into track {}", removed, kept)

    def end(self) -> None:
        """Forgets the temporary guests."""
        self._guests = {}
        self._unplaced = []
        self._last_number = 0

    @property
    def guests(self) -> dict[int, Person]:
        """The temporary guests by track index."""
        return dict(self._guests)

    def restore(self, guests: dict[int, Person]) -> None:
        """Replaces the temporary guests with `guests`, by track index."""
        self._guests = dict(guests)
        self._last_number = max((guest.guest_number for guest in guests.values()), default=0)

    async def forget(self, name: str) -> bool:
        """Deletes the stored person named `name` and returns whether one existed.

        The person's voice profile, lexicon aliases, terms, events and revisions leave with it;
        the owner keeps its person row and loses its profile. The deletes commit together in one
        transaction.
        """
        person = await self.named(name)
        if person is None:
            return False
        removed = 0
        async with self._database.transaction():
            if person.person_id != OWNER:
                await self._persons.delete(person.person_id)
                removed = await self._lexicon.forget_person(person.person_id)
            await self._gallery.forget(person.person_id)
        logger.info("Forgot person {} and {} lexicon rows", person.person_id, removed)
        return True

    async def forget_voice(self, name: str) -> bool:
        """Deletes the voice profile of the stored person named `name`, keeping the person.

        Returns:
            Whether a person of that name exists.
        """
        person = await self.named(name)
        if person is None:
            return False
        await self._gallery.forget(person.person_id)
        logger.info("Forgot the voice of person {}", person.person_id)
        return True

    async def named(self, name: str) -> Person | None:
        """Returns the stored person with the name `name` in any case, or None."""
        for person in await self._persons.persons():
            names = await self._persons.names(person.person_id)
            if name.casefold() in (n.casefold() for n in names):
                return person
        return None

    async def _store(self, label: str, name: str) -> Person:
        """Stores the temporary guest labelled `label` as the person `name`.

        A guest with a track takes its track's voice; a guest without one starts without a voice.
        """
        track, guest = next(
            ((track, guest) for track, guest in self._guests.items() if display(guest) == label),
            (None, None),
        )
        if track is None:
            guest = next(guest for guest in self._unplaced if display(guest) == label)
            self._unplaced.remove(guest)
        else:
            del self._guests[track]
        person = guest.model_copy(
            update={"name": name, "guest_number": None, "last_spoken_ts": self._now()}
        )
        await self._persons.add(person)
        if track is not None:
            await self._gallery.enrol(person.person_id, self._tracks.embeddings(track))
        return person

    async def _new_guest(self) -> Person:
        """Returns a new temporary guest numbered after every guest number in use."""
        number = max(await self._persons.next_guest_number(), self._last_number + 1)
        self._last_number = number
        return Person(
            person_id=new_id("PN"),
            name=None,
            guest_number=number,
            created_ts=self._now(),
            last_spoken_ts=None,
        )
