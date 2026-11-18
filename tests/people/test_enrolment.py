import pytest

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import Person
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.display import display
from jarvis.people.enrolment import Enrolment
from jarvis.people.owner_name import OwnerName
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery
from tests.contracts.samples import LEXICON_ALIAS, LEXICON_TERM
from tests.fakes.owner import owner
from tests.people.voices import DENIS, VARGA, STRANGER, voice

STORED = Person(person_id="PN-S", name=None, guest_number=1, created_ts=1.0, last_spoken_ts=None)


@pytest.fixture
def lexicon(database: Database) -> LexiconStore:
    return LexiconStore(database)


@pytest.fixture
def enrolment(
    persons: PersonStore,
    gallery: VoiceGallery,
    tracks: TrackAssigner,
    config: PeopleConfig,
    lexicon: LexiconStore,
    database: Database,
) -> Enrolment:
    return Enrolment(
        persons,
        gallery,
        tracks,
        owner("Denis", persons),
        config,
        lexicon,
        database,
        now=lambda: 70.0,
    )


async def test_introduce_names_an_unnamed_stored_person_the_owner_included(
    database: Database,
    gallery: VoiceGallery,
    tracks: TrackAssigner,
    config: PeopleConfig,
    lexicon: LexiconStore,
):
    persons = PersonStore(database)
    await persons.seed_owner()
    named = OwnerName(persons)
    await named.load()
    assert (named.name, named.label, display(await persons.get(OWNER))) == (
        None,
        "the owner",
        "the owner",
    )
    enrolment = Enrolment(
        persons, gallery, tracks, named, config, lexicon, database, now=lambda: 70.0
    )
    person = await enrolment.introduce("Denis", "the owner")
    assert (person.person_id, person.name, named.label) == (OWNER, "Denis", "Denis")
    assert (await persons.get(OWNER)).name == "Denis"
    restarted = OwnerName(persons)
    await restarted.load()
    assert restarted.label == "Denis"


async def test_a_temporary_guest_is_forgotten_at_conversation_end(
    enrolment: Enrolment, persons: PersonStore, tracks: TrackAssigner
):
    guest = await enrolment.guest(tracks.place(voice(STRANGER), 1.0))
    enrolment.end()
    assert not enrolment.temporary("Guest 1")
    assert await persons.get(guest.person_id) is None
    assert (await enrolment.guest(0)).person_id != guest.person_id


async def test_introduce_stores_a_temporary_guest_under_its_name_with_its_voice(
    enrolment: Enrolment,
    persons: PersonStore,
    voices: VoiceProfileStore,
    gallery: VoiceGallery,
    tracks: TrackAssigner,
):
    track = tracks.place(voice(VARGA), 1.0)
    tracks.place(voice(VARGA, 0.9), 1.0)
    guest = await enrolment.guest(track)
    named = await enrolment.introduce("Varga", "Guest 1")
    assert (named.person_id, named.name, named.guest_number) == (guest.person_id, "Varga", None)
    assert await persons.get(guest.person_id) == named
    assert len((await voices.get(guest.person_id)).embeddings) == 2
    assert gallery.scores(voice(VARGA))[guest.person_id] > 0.9
    assert not enrolment.temporary("Guest 1")


async def test_introduce_without_a_label_creates_a_new_person_without_a_voice(
    enrolment: Enrolment, persons: PersonStore, gallery: VoiceGallery
):
    named = await enrolment.introduce("Z")
    assert (await persons.get(named.person_id)).name == "Z"
    assert not gallery.knows(named.person_id)
    assert (await enrolment.named("z")).person_id == named.person_id


async def test_introduce_refuses_a_known_name_and_a_named_label_and_changes_nothing(
    enrolment: Enrolment, persons: PersonStore, gallery: VoiceGallery, tracks: TrackAssigner
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Maya")
    await gallery.enrol("PN-S", [voice(VARGA)])
    await gallery.enrol(OWNER, [voice(DENIS)])
    await enrolment.guest(tracks.place(voice(STRANGER), 1.0))
    before = (await persons.persons(), gallery.embeddings("PN-S"), gallery.embeddings(OWNER))
    with pytest.raises(ValueError, match="Maya is a person with a name"):
        await enrolment.introduce("Z", "Maya")
    with pytest.raises(ValueError, match="Denis is a person with a name"):
        await enrolment.introduce("Z", "Denis")
    with pytest.raises(ValueError, match="maya is already known"):
        await enrolment.introduce("maya", "Guest 2")
    after = (await persons.persons(), gallery.embeddings("PN-S"), gallery.embeddings(OWNER))
    assert str(after) == str(before)
    assert enrolment.temporary("Guest 2")


async def test_guest_numbers_stay_unique_within_a_conversation(
    enrolment: Enrolment, tracks: TrackAssigner
):
    await enrolment.guest(tracks.place(voice(VARGA), 2.0))
    await enrolment.introduce("Varga", "Guest 1")
    other = await enrolment.guest(tracks.place(voice(STRANGER), 2.0))
    assert other.guest_number == 2


async def test_the_first_voice_at_length_enrols_as_the_owner(
    enrolment: Enrolment, gallery: VoiceGallery, tracks: TrackAssigner, config: PeopleConfig
):
    track = tracks.place(voice(DENIS), config.owner_enrol_s / 2)
    other = tracks.place(voice(VARGA), config.owner_enrol_s)
    assert enrolment.owner_voice(track)
    assert not enrolment.owner_voice(other)
    assert not await enrolment.enrol_owner()
    assert not gallery.knows(OWNER)
    tracks.place(voice(DENIS, 0.95), config.owner_enrol_s / 2)
    assert await enrolment.enrol_owner()
    assert gallery.scores(voice(DENIS))[OWNER] > 0.9
    assert not enrolment.owner_voice(track)


async def test_the_owner_enrols_across_the_tracks_of_a_split_voice(
    enrolment: Enrolment, gallery: VoiceGallery, tracks: TrackAssigner, config: PeopleConfig
):
    third = config.owner_enrol_s / 3 + 0.1
    tracks.place(voice(DENIS), third)
    split = tracks.place(voice(DENIS, 0.2, towards=STRANGER), third)
    await enrolment.guest(split)
    assert split == 1
    assert not await enrolment.enrol_owner()
    tracks.place(voice(DENIS, 0.7, towards=STRANGER), third)
    enrolment.merge(*tracks.merge())
    assert not enrolment.temporary("Guest 1")
    assert await enrolment.enrol_owner()
    assert len(gallery.embeddings(OWNER)) == 3


async def test_forget_deletes_a_person_by_any_of_its_names(
    enrolment: Enrolment, persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")
    await gallery.enrol("PN-S", [voice(VARGA)])
    assert await enrolment.forget("varga")
    assert await persons.get("PN-S") is None
    assert await voices.get("PN-S") is None
    assert gallery.scores(voice(VARGA)) == {}
    assert not await enrolment.forget("Varga")


async def test_forget_of_the_owner_deletes_the_profile_and_keeps_the_person(
    enrolment: Enrolment, persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery
):
    await gallery.enrol(OWNER, [voice(DENIS)])
    assert await enrolment.forget("Denis")
    assert await voices.get(OWNER) is None
    assert (await persons.get(OWNER)).name == "Denis"


async def test_forget_removes_the_persons_lexicon_rows(
    enrolment: Enrolment, persons: PersonStore, lexicon: LexiconStore
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")
    await lexicon.upsert_term(LEXICON_TERM)
    await lexicon.upsert_alias(LEXICON_ALIAS.model_copy(update={"person_id": "PN-S"}))
    await lexicon.upsert_alias(
        LEXICON_ALIAS.model_copy(
            update={"alias_id": "AL-owner", "person_id": OWNER, "alias": "heard by the owner"}
        )
    )
    assert await enrolment.forget("Varga")
    assert await lexicon.aliases("PN-S", ["candidate"]) == []
    assert len(await lexicon.aliases(OWNER, ["candidate"])) == 1


async def test_forget_voice_deletes_the_profile_and_keeps_the_person(
    enrolment: Enrolment, persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")
    await gallery.enrol("PN-S", [voice(VARGA)])
    assert await enrolment.forget_voice("varga")
    assert await voices.get("PN-S") is None
    assert (await persons.get("PN-S")).name == "Varga"
    assert not await enrolment.forget_voice("Sam")
