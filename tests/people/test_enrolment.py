import pytest

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import Person
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.turn_log import TurnLog
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.display import display
from jarvis.people.enrolment import Enrolment
from jarvis.people.owner_name import OwnerName
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery
from tests.contracts.samples import LEXICON_ALIAS, LEXICON_TERM
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.people.voices import DENIS, VARGA, STRANGER, voice

STORED = Person(person_id="PN-S", name=None, guest_number=1, created_ts=1.0, last_spoken_ts=None)


@pytest.fixture
def lexicon(database: Database) -> LexiconStore:
    return LexiconStore(database)


@pytest.fixture
def turns(database: Database) -> TurnLog:
    return TurnLog(database, FakeEmbedder())


@pytest.fixture
def enrolment(
    persons: PersonStore,
    gallery: VoiceGallery,
    tracks: TrackAssigner,
    config: PeopleConfig,
    lexicon: LexiconStore,
    turns: TurnLog,
    database: Database,
) -> Enrolment:
    return Enrolment(
        persons,
        gallery,
        tracks,
        owner("Denis", persons),
        config,
        lexicon,
        turns,
        database,
        now=lambda: 70.0,
    )


async def test_the_owner_introduced_under_its_label_learns_its_name(
    database: Database,
    gallery: VoiceGallery,
    tracks: TrackAssigner,
    config: PeopleConfig,
    lexicon: LexiconStore,
    turns: TurnLog,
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
        persons, gallery, tracks, named, config, lexicon, turns, database, now=lambda: 70.0
    )
    person = await enrolment.introduce("the owner", "Denis")
    assert (person.person_id, person.name, named.label) == (OWNER, "Denis", "Denis")
    assert (await persons.get(OWNER)).name == "Denis"
    restarted = OwnerName(persons)
    await restarted.load()
    assert restarted.label == "Denis"


async def test_temporary_guests_number_after_the_stored_guests(
    enrolment: Enrolment, persons: PersonStore, tracks: TrackAssigner
):
    await persons.add(STORED)
    varga, stranger = tracks.place(voice(VARGA), 2.0), tracks.place(voice(STRANGER), 2.0)
    assert (await enrolment.guest(varga)).guest_number == 2
    assert (await enrolment.guest(stranger)).guest_number == 3
    assert (await enrolment.guest(varga)).guest_number == 2
    assert enrolment.temporary("Guest 3")
    assert sorted(p.person_id for p in await persons.persons()) == ["PN-S", OWNER]


async def test_a_temporary_guest_is_forgotten_at_conversation_end(
    enrolment: Enrolment, persons: PersonStore, tracks: TrackAssigner
):
    guest = await enrolment.guest(tracks.place(voice(STRANGER), 1.0))
    enrolment.end()
    assert not enrolment.temporary("Guest 1")
    assert await persons.get(guest.person_id) is None
    assert (await enrolment.guest(0)).person_id != guest.person_id


async def test_keep_stores_the_guest_and_its_profile(
    enrolment: Enrolment,
    persons: PersonStore,
    voices: VoiceProfileStore,
    gallery: VoiceGallery,
    tracks: TrackAssigner,
):
    track = tracks.place(voice(VARGA), 1.0)
    tracks.place(voice(VARGA, 0.9), 1.0)
    guest = await enrolment.guest(track)
    kept = await enrolment.keep("Guest 1")
    assert kept == guest.model_copy(update={"last_spoken_ts": 70.0})
    assert await persons.get(guest.person_id) == kept
    assert len((await voices.get(guest.person_id)).embeddings) == 2
    assert gallery.scores(voice(VARGA))[guest.person_id] > 0.9
    assert not enrolment.temporary("Guest 1")


async def test_introduce_keeps_and_renames_a_temporary_guest(
    enrolment: Enrolment, persons: PersonStore, tracks: TrackAssigner
):
    guest = await enrolment.guest(tracks.place(voice(VARGA), 1.0))
    named = await enrolment.introduce("Guest 1", "Varga")
    assert (named.person_id, named.name, named.guest_number) == (guest.person_id, "Varga", 1)
    assert await persons.names(guest.person_id) == ["Varga", "Guest 1"]


async def test_introduce_with_a_stored_name_attaches_the_voice_to_that_person(
    enrolment: Enrolment, persons: PersonStore, gallery: VoiceGallery, tracks: TrackAssigner
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")
    await gallery.enrol("PN-S", [voice(VARGA)])
    guest = await enrolment.guest(tracks.place(voice(VARGA, 0.9), 1.0))
    named = await enrolment.introduce(f"Guest {guest.guest_number}", "varga")
    assert named.person_id == "PN-S"
    assert not enrolment.temporary(f"Guest {guest.guest_number}")
    assert len(gallery.embeddings("PN-S")) == 2
    assert sorted(p.person_id for p in await persons.persons()) == ["PN-S", OWNER]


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


async def test_a_merge_moves_the_later_guests_down_with_their_tracks(
    enrolment: Enrolment, tracks: TrackAssigner
):
    tracks.place(voice(DENIS), 2.0)
    tracks.place(voice(DENIS, 0.2, towards=STRANGER), 2.0)
    varga = await enrolment.guest(tracks.place(voice(VARGA), 2.0))
    enrolment.merge(0, 1)
    assert (await enrolment.guest(1)).person_id == varga.person_id


async def test_introduce_renames_a_stored_guest(enrolment: Enrolment, persons: PersonStore):
    await persons.add(STORED)
    named = await enrolment.introduce("Guest 1", "Varga")
    assert named.person_id == "PN-S"
    assert (await persons.get("PN-S")).name == "Varga"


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


async def test_keep_of_an_unknown_label_raises(enrolment: Enrolment):
    with pytest.raises(ValueError, match="No temporary guest is labelled Guest 9"):
        await enrolment.keep("Guest 9")


async def test_introducing_an_unknown_label_raises(enrolment: Enrolment):
    with pytest.raises(ValueError, match="No voice is labelled Guest 9"):
        await enrolment.introduce("Guest 9", "Sam")


async def test_introducing_a_known_name_with_an_unknown_label_raises(
    enrolment: Enrolment, persons: PersonStore, gallery: VoiceGallery
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")
    await gallery.enrol("PN-S", [voice(VARGA)])
    with pytest.raises(ValueError, match="No voice is labelled Guest 9"):
        await enrolment.introduce("Guest 9", "Varga")


async def test_naming_a_stored_guest_moves_their_turns_to_the_named_person(
    enrolment: Enrolment,
    persons: PersonStore,
    gallery: VoiceGallery,
    turns: TurnLog,
    database: Database,
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")
    await gallery.enrol("PN-S", [voice(VARGA)])
    await persons.add(
        Person(person_id="PN-G", name=None, guest_number=2, created_ts=2.0, last_spoken_ts=None)
    )
    await ConversationStore(database).open("C-1", 1.0)
    await turns.append(turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="PN-G"))
    named = await enrolment.introduce("Guest 2", "varga")
    assert named.person_id == "PN-S"
    assert (await turns.get("T-1")).person_id == "PN-S"


async def test_a_failing_lexicon_delete_keeps_the_person(
    enrolment: Enrolment,
    persons: PersonStore,
    lexicon: LexiconStore,
    monkeypatch: pytest.MonkeyPatch,
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")

    async def fail(person_id: str) -> int:
        raise RuntimeError("disk")

    monkeypatch.setattr(lexicon, "forget_person", fail)
    with pytest.raises(RuntimeError):
        await enrolment.forget("Varga")
    stored = await persons.get("PN-S")
    assert stored is not None and stored.name == "Varga"


async def test_a_failing_turn_move_keeps_the_stored_guest(
    enrolment: Enrolment,
    persons: PersonStore,
    gallery: VoiceGallery,
    turns: TurnLog,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
):
    await persons.add(STORED)
    await persons.rename("PN-S", "Varga")
    await gallery.enrol("PN-S", [voice(VARGA)])
    await persons.add(
        Person(person_id="PN-G", name=None, guest_number=2, created_ts=2.0, last_spoken_ts=None)
    )
    await ConversationStore(database).open("C-1", 1.0)
    await turns.append(turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="PN-G"))

    async def fail(person_id: str) -> None:
        raise RuntimeError("disk")

    monkeypatch.setattr(persons, "delete", fail)
    with pytest.raises(RuntimeError):
        await enrolment.introduce("Guest 2", "varga")
    assert (await turns.get("T-1")).person_id == "PN-G"
    assert await persons.get("PN-G") is not None
