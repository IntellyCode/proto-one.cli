import time
from collections.abc import Callable

from loguru import logger

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import Person
from jarvis.ids import new_id
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.display import display
from jarvis.people.owner_name import OwnerName
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery


class Enrolment:
    """The guests of the current conversation and the people Jarvis keeps or forgets.

    Each unassigned track carries a temporary guest `Guest N`, held in memory alone and
    numbered after the stored guests and the conversation's earlier guests. `keep` makes a
    temporary guest permanent: its person row is stored with its guest number, and its profile
    from its track's embeddings. `introduce` keeps the guest labelled `label` and records its
    name; a name that is already a stored person's name joins the guest's voice to that person's
    profile, moves the guest's turns to that person and drops the guest; the owner's name,
    introduced under the owner's label, goes through `OwnerName.learn`. Until the owner enrols a
    profile, the conversation's first track is the owner's voice, and tracks that
    `TrackAssigner.merge` joins to it count as the owner's speech; `enrol_owner` gives the owner
    that voice once the track holds `owner_enrol_s` seconds of speech. `merge` follows a merge of
    two tracks. `end` forgets the temporary guests. `forget` deletes a stored person with its
    names, profile and lexicon rows; the owner keeps its person row and loses its profile. Time
    comes from `now`.
    """

    def __init__(
        self,
        persons: PersonStore,
        gallery: VoiceGallery,
        tracks: TrackAssigner,
        owner: OwnerName,
        config: PeopleConfig,
        lexicon: LexiconStore,
        turns: TurnLog,
        database: Database,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._persons = persons
        self._owner = owner
        self._gallery = gallery
        self._tracks = tracks
        self._lexicon = lexicon
        self._turns = turns
        self._database = database
        self._owner_enrol_s = config.owner_enrol_s
        self._now = now
        self._guests: dict[int, Person] = {}

    def temporary(self, label: str) -> bool:
        """Returns whether `label` is the label of a temporary guest."""
        return any(display(guest) == label for guest in self._guests.values())

    async def guest(self, track: int) -> Person:
        """Returns the temporary guest of `track`, giving the track one when it has none."""
        if track not in self._guests:
            numbers = [guest.guest_number for guest in self._guests.values()]
            number = max([await self._persons.next_guest_number(), *[n + 1 for n in numbers]])
            self._guests[track] = Person(
                person_id=new_id("PN"),
                name=None,
                guest_number=number,
                created_ts=self._now(),
                last_spoken_ts=None,
            )
        return self._guests[track]

    async def keep(self, label: str) -> Person:
        """Stores the temporary guest labelled `label` as a permanent guest and returns it.

        Raises:
            ValueError: No temporary guest carries `label`.
        """
        found = next(
            (
                (track, guest)
                for track, guest in self._guests.items()
                if display(guest) == label
            ),
            None,
        )
        if found is None:
            raise ValueError(f"No temporary guest is labelled {label}")
        track, guest = found
        del self._guests[track]
        person = guest.model_copy(update={"last_spoken_ts": self._now()})
        await self._persons.add(person)
        await self._gallery.enrol(person.person_id, self._tracks.embeddings(track))
        logger.info("Kept {} as person {}", label, person.person_id)
        return person

    async def introduce(self, label: str, name: str) -> Person:
        """Names the voice labelled `label` `name` and returns the person it belongs to.

        When `name` is a stored person's name, the voice joins that person's profile and the
        guest labelled `label` is dropped. Otherwise the guest is kept and named `name`.

        Raises:
            ValueError: No voice carries `label`.
        """
        named = await self.named(name)
        if named is not None and display(named) != label:
            await self._attach(label, named)
            logger.info("Attached {} to person {}", label, named.person_id)
            return named
        if self.temporary(label):
            person = await self.keep(label)
        else:
            person = next(
                (p for p in await self._persons.persons() if display(p) == label), None
            )
            if person is None:
                raise ValueError(f"No voice is labelled {label}")
        if person.person_id == OWNER:
            await self._owner.learn(name)
        else:
            await self._persons.rename(person.person_id, name)
        logger.info("Named {} {}", label, name)
        return person.model_copy(update={"name": name})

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

    @property
    def guests(self) -> dict[int, Person]:
        """The temporary guests by track index."""
        return dict(self._guests)

    def restore(self, guests: dict[int, Person]) -> None:
        """Replaces the temporary guests with `guests`, by track index."""
        self._guests = dict(guests)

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

    async def named(self, name: str) -> Person | None:
        """Returns the stored person with the name `name` in any case, or None."""
        for person in await self._persons.persons():
            names = await self._persons.names(person.person_id)
            if name.casefold() in (n.casefold() for n in names):
                return person
        return None

    async def _attach(self, label: str, person: Person) -> None:
        """Joins the voice labelled `label` to `person`'s profile.

        A stored guest's turns move to `person` and the guest leaves in one transaction.

        Raises:
            ValueError: No voice carries `label`.
        """
        vectors = self._gallery.embeddings(person.person_id)
        track = next((t for t, guest in self._guests.items() if display(guest) == label), None)
        if track is not None:
            del self._guests[track]
            vectors += self._tracks.embeddings(track)
        else:
            guest = next(
                (p for p in await self._persons.persons() if display(p) == label), None
            )
            if guest is None:
                raise ValueError(f"No voice is labelled {label}")
            vectors += self._gallery.embeddings(guest.person_id)
            async with self._database.transaction():
                await self._turns.reassign(guest.person_id, person.person_id)
                await self._persons.delete(guest.person_id)
                await self._gallery.forget(guest.person_id)
        await self._gallery.enrol(person.person_id, vectors)
