import pytest

from jarvis.contracts import Person, SpeakerCorrected, SpeakerLabel
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster
from jarvis.people.speaker_corrector import SpeakerCorrector
from jarvis.people.voice_gallery import VoiceGallery
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.people.voices import DENIS, VARGA, STRANGER, voice
from tests.turns.fakes import RecordingBus


@pytest.fixture
def lexicon(database: Database) -> LexiconStore:
    return LexiconStore(database)


@pytest.fixture
def turns(database: Database) -> TurnLog:
    return TurnLog(database, FakeEmbedder())


@pytest.fixture
def enrolment(persons, gallery, tracks, config, lexicon, database) -> Enrolment:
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


@pytest.fixture
def store(database: Database) -> SpeakerCorrectionStore:
    return SpeakerCorrectionStore(database)


@pytest.fixture
def roster() -> Roster:
    return Roster()


@pytest.fixture
def bus() -> RecordingBus:
    return RecordingBus()


@pytest.fixture
def corrector(
    store: SpeakerCorrectionStore,
    roster: Roster,
    enrolment: Enrolment,
    gallery: VoiceGallery,
    turns: TurnLog,
    bus: RecordingBus,
) -> SpeakerCorrector:
    return SpeakerCorrector(store, roster, enrolment, gallery, turns, bus, now=lambda: 90.0)


def label(segment_id: str, person_id: str) -> SpeakerLabel:
    return SpeakerLabel(
        segment_id=segment_id,
        start_ts=1.0,
        end_ts=1.5,
        person_id=person_id,
        display="Guest 1",
        band="unknown",
        score=0.5,
    )


def owner_person() -> Person:
    return Person(
        person_id="owner", name="Denis", guest_number=None, created_ts=0.0, last_spoken_ts=None
    )


async def test_each_segment_of_each_turn_labelled_as_someone_else_is_recorded(
    corrector, roster, store, varga_row, bus: RecordingBus
):
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(VARGA))
    roster.record("U-1", label("S-2", "owner"), owner_person(), voice(VARGA))
    roster.record("U-2", label("S-3", "owner"), owner_person(), voice(VARGA))
    first = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    second = turn("T-2", "C-1", 5.0, "again", speaker="user", utterance_id="U-2")
    assert await corrector.correct("Varga", [first, second]) == 3
    corrections = await store.corrections()
    assert [item.segment_id for item in corrections] == ["S-1", "S-2", "S-3"]
    assert [item.turn_id for item in corrections] == ["T-1", "T-1", "T-2"]
    assert {item.corrected_id for item in corrections} == {"PN-L"}
    assert {item.attributed_id for item in corrections} == {"owner"}
    [event] = bus.of(SpeakerCorrected)
    assert (event.turn_ids, event.person_id, event.display) == (["T-1", "T-2"], "PN-L", "Varga")


async def test_a_correction_moves_the_stored_turn_to_the_named_person(
    corrector, turns: TurnLog, roster, varga_row, database: Database
):
    await ConversationStore(database).open("C-1", 0.0)
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    await turns.append(record)
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(VARGA))
    assert await corrector.correct("Varga", [record]) == 1
    assert (await turns.get("T-1")).person_id == "PN-L"


async def test_a_correction_to_the_turns_own_person_leaves_it(
    corrector, turns: TurnLog, roster, varga_row, database: Database
):
    await ConversationStore(database).open("C-1", 0.0)
    record = turn(
        "T-1", "C-1", 1.0, "hello", speaker="user", person_id="PN-L", utterance_id="U-1"
    )
    await turns.append(record)
    roster.record("U-1", label("S-1", "PN-L"), varga_row, voice(VARGA))
    assert await corrector.correct("Varga", [record]) == 0
    assert (await turns.get("T-1")).person_id == "PN-L"


async def test_a_persons_only_clip_moves_and_the_person_stays_without_a_voice(
    corrector, roster, store, persons, gallery: VoiceGallery, varga_row
):
    await gallery.enrol("owner", [voice(DENIS)])
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(DENIS))
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    assert await corrector.correct("Varga", [record]) == 1
    assert gallery.embeddings("PN-L") and len(gallery.embeddings("PN-L")) == 1
    assert gallery.scores(voice(DENIS)) == {"PN-L": pytest.approx(1.0)}
    assert not gallery.knows("owner")
    assert (await persons.get("owner")).name == "Denis"
    assert await store.pending() == []


async def test_the_incident_moves_two_utterances_to_z_and_leaves_denis_and_maya_intact(
    corrector,
    enrolment: Enrolment,
    roster,
    persons,
    gallery: VoiceGallery,
    turns: TurnLog,
    database: Database,
):
    maya = Person(
        person_id="PN-N", name="Maya", guest_number=1, created_ts=1.0, last_spoken_ts=None
    )
    await persons.add(maya)
    await gallery.enrol("owner", [voice(DENIS), voice(DENIS, 0.9)])
    await gallery.enrol("PN-N", [voice(VARGA), voice(VARGA, 0.9)])
    await ConversationStore(database).open("C-1", 0.0)
    own = turn("T-0", "C-1", 0.5, "Earlier words.", speaker="user", person_id="owner")
    as_denis = turn(
        "T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="owner", utterance_id="U-1"
    )
    as_maya = turn(
        "T-2", "C-1", 2.0, "Another guest.", speaker="user", person_id="PN-N", utterance_id="U-2"
    )
    for record in (own, as_denis, as_maya):
        await turns.append(record)
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(STRANGER))
    roster.record("U-2", label("S-2", "PN-N"), maya, voice(STRANGER, 0.9))
    before = (await persons.persons(), gallery.embeddings("owner"), gallery.embeddings("PN-N"))
    with pytest.raises(ValueError):
        await enrolment.introduce("Z", "Maya")
    with pytest.raises(ValueError):
        await enrolment.introduce("Z", "Denis")
    assert await corrector.correct("Z", [as_denis, as_maya]) is None
    z = await enrolment.introduce("Z")
    assert await corrector.correct("Z", [as_denis]) == 1
    assert await corrector.correct("Z", [as_maya]) == 1
    assert len(gallery.embeddings(z.person_id)) == 2
    assert gallery.scores(voice(STRANGER))[z.person_id] > 0.9
    assert [(await turns.get(t)).person_id for t in ("T-0", "T-1", "T-2")] == [
        "owner",
        z.person_id,
        z.person_id,
    ]
    after = [p for p in await persons.persons() if p.person_id != z.person_id]
    assert sorted(after, key=str) == sorted(before[0], key=str)
    assert str(gallery.embeddings("owner")) == str(before[1])
    assert str(gallery.embeddings("PN-N")) == str(before[2])


async def test_a_second_correction_of_a_turn_moves_the_clip_from_the_first_target(
    corrector, enrolment: Enrolment, roster, gallery: VoiceGallery, varga_row
):
    await gallery.enrol("owner", [voice(DENIS), voice(DENIS, 0.9)])
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(STRANGER))
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    z = await enrolment.introduce("Z")
    await corrector.correct("Z", [record])
    assert [lb.person_id for lb in roster.labels("U-1")] == [z.person_id]
    await corrector.correct("Varga", [record])
    assert gallery.scores(voice(STRANGER))["PN-L"] > 0.9
    assert not gallery.knows(z.person_id)
    assert [lb.display for lb in roster.labels("U-1")] == ["Varga"]


async def test_the_same_correction_twice_holds_the_clip_once(
    corrector, roster, gallery: VoiceGallery, varga_row
):
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(STRANGER))
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    await corrector.correct("Varga", [record])
    assert await corrector.correct("Varga", [record]) == 0
    assert len(gallery.embeddings("PN-L")) == 1


async def test_that_wasnt_maya_takes_the_guests_clip_from_maya_and_keeps_her_others(
    corrector, roster, persons, gallery: VoiceGallery, turns: TurnLog, database: Database
):
    maya = Person(
        person_id="PN-N", name="Maya", guest_number=None, created_ts=1.0, last_spoken_ts=None
    )
    await persons.add(maya)
    misheard = voice(STRANGER)
    await gallery.enrol("PN-N", [voice(VARGA), voice(VARGA, 0.9), misheard])
    await ConversationStore(database).open("C-1", 0.0)
    record = turn(
        "T-1", "C-1", 1.0, "Hello there.", speaker="user", person_id="PN-N", utterance_id="U-1"
    )
    await turns.append(record)
    roster.record("U-1", label("S-1", "PN-N"), maya, misheard)
    assert await corrector.correct(None, [record]) == 1
    assert len(gallery.embeddings("PN-N")) == 2
    assert max(misheard @ e for e in gallery.embeddings("PN-N")) < 0.5
    assert (await persons.get("PN-N")) == maya
    [heard] = roster.labels("U-1")
    assert (heard.person_id, heard.display) == (None, "Guest 1")
    moved = (await turns.get("T-1")).person_id
    assert moved not in ("PN-N", None, "owner")
    assert await persons.get(moved) is None
