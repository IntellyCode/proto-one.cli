from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import Person
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore
from jarvis.memory.person_store import PersonStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery
from tests.db_template import preopened


@pytest.fixture
def config(base_config: JarvisConfig) -> PeopleConfig:
    return base_config.people


@pytest.fixture
async def database(migrated_database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "jarvis.db"
    database = Database()
    with preopened(migrated_database, path, monkeypatch):
        await database.open(path)
    yield database
    await database.close()


@pytest.fixture
async def persons(database: Database) -> PersonStore:
    store = PersonStore(database)
    await store.seed_owner()
    await store.rename("owner", "Denis")
    return store


@pytest.fixture
async def varga_row(persons: PersonStore) -> Person:
    row = Person(
        person_id="PN-L", name="Varga", guest_number=1, created_ts=1.0, last_spoken_ts=None
    )
    await persons.add(row)
    return row


@pytest.fixture
def voices(database: Database) -> VoiceProfileStore:
    return VoiceProfileStore(database)


@pytest.fixture
def kv(database: Database) -> KvStore:
    return KvStore(database)


@pytest.fixture
def gallery(voices: VoiceProfileStore, kv: KvStore, config: PeopleConfig) -> VoiceGallery:
    return VoiceGallery(voices, kv, config, now=lambda: 50.0)


@pytest.fixture
def tracks() -> TrackAssigner:
    return TrackAssigner()
