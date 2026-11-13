import pytest
from loguru import logger

from jarvis.contracts import Person, SpeakerLabel
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster
from jarvis.people.speaker_corrector import SpeakerCorrector
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.people.voices import VARGA, voice


@pytest.fixture
def lexicon(database: Database) -> LexiconStore:
    return LexiconStore(database)


@pytest.fixture
def turns(database: Database) -> TurnLog:
    return TurnLog(database, FakeEmbedder())


@pytest.fixture
def enrolment(persons, gallery, tracks, config, lexicon, turns, database) -> Enrolment:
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


@pytest.fixture
def store(database: Database) -> SpeakerCorrectionStore:
    return SpeakerCorrectionStore(database)


@pytest.fixture
def roster() -> Roster:
    return Roster()


@pytest.fixture
def corrector(
    store: SpeakerCorrectionStore, roster: Roster, enrolment: Enrolment, turns: TurnLog
) -> SpeakerCorrector:
    return SpeakerCorrector(store, roster, enrolment, turns, now=lambda: 90.0)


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


async def test_an_unknown_name_corrects_nothing_and_returns_none(corrector, store):
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    assert await corrector.correct("Nobody", record) is None
    assert await store.corrections() == []


async def test_each_segment_labelled_as_someone_else_is_recorded(
    corrector, roster, store, varga_row
):
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(VARGA))
    roster.record("U-1", label("S-2", "owner"), owner_person(), voice(VARGA))
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    assert await corrector.correct("Varga", record) == 2
    corrections = await store.corrections()
    assert [item.segment_id for item in corrections] == ["S-1", "S-2"]
    assert {item.corrected_id for item in corrections} == {"PN-L"}
    assert {item.attributed_id for item in corrections} == {"owner"}


async def test_a_segment_already_labelled_as_the_named_person_is_skipped(
    corrector, roster, store, varga_row
):
    roster.record("U-1", label("S-1", "PN-L"), varga_row, voice(VARGA))
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    assert await corrector.correct("Varga", record) == 0
    assert await store.corrections() == []


async def test_a_segment_without_an_embedding_is_skipped(corrector, roster, store, varga_row):
    roster.record("U-1", label("S-1", "owner"), owner_person(), None)
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    assert await corrector.correct("Varga", record) == 0
    assert await store.corrections() == []


async def test_a_turn_without_an_utterance_records_nothing(corrector, roster, store, varga_row):
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(VARGA))
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user")
    assert await corrector.correct("Varga", record) == 0
    assert await store.corrections() == []


async def test_a_correction_moves_the_stored_turn_to_the_named_person(
    corrector, turns: TurnLog, roster, varga_row, database: Database
):
    await ConversationStore(database).open("C-1", 0.0)
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    await turns.append(record)
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(VARGA))
    assert await corrector.correct("Varga", record) == 1
    assert (await turns.get("T-1")).person_id == "PN-L"


async def test_a_correction_logs_the_turns_earlier_person(
    corrector, turns: TurnLog, roster, varga_row, database: Database
):
    await ConversationStore(database).open("C-1", 0.0)
    record = turn("T-1", "C-1", 1.0, "hello", speaker="user", utterance_id="U-1")
    await turns.append(record)
    roster.record("U-1", label("S-1", "owner"), owner_person(), voice(VARGA))
    infos = []
    sink = logger.add(infos.append, level="INFO", format="{message}")
    try:
        assert await corrector.correct("Varga", record) == 1
    finally:
        logger.remove(sink)
    assert "Recorded 1 speaker corrections of turn T-1 from owner to PN-L" in [
        line.rstrip("\n") for line in infos
    ]


async def test_a_correction_to_the_turns_own_person_leaves_it(
    corrector, turns: TurnLog, roster, varga_row, database: Database
):
    await ConversationStore(database).open("C-1", 0.0)
    record = turn(
        "T-1", "C-1", 1.0, "hello", speaker="user", person_id="PN-L", utterance_id="U-1"
    )
    await turns.append(record)
    roster.record("U-1", label("S-1", "PN-L"), varga_row, voice(VARGA))
    assert await corrector.correct("Varga", record) == 0
    assert (await turns.get("T-1")).person_id == "PN-L"
