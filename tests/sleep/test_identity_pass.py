from pathlib import Path

import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.contracts import Person, SpeakerCorrection
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.voice_gallery import VoiceGallery
from jarvis.sleep.identity_pass import IdentityPass, _equal_error
from tests.db_template import preopened
from tests.people.voices import DENIS, VARGA, OTHER, STRANGER, voice

MISHEARD = voice(VARGA, 0.9, towards=STRANGER)
OWNER_VOICES = [voice(DENIS, c, towards=OTHER) for c in (0.85, 0.88, 0.9, 0.92, 0.95, 1.0)]
VARGA_VOICES = [voice(VARGA, c, towards=OTHER) for c in (0.86, 0.89, 0.91, 0.94, 0.97, 1.0)]


@pytest.fixture
async def database(migrated_database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "jarvis.db"
    database = Database()
    with preopened(migrated_database, path, monkeypatch):
        await database.open(path)
    yield database
    await database.close()


@pytest.fixture
async def gallery(database: Database, base_config: JarvisConfig) -> VoiceGallery:
    persons = PersonStore(database)
    await persons.seed_owner()
    await persons.rename("owner", "Denis")
    await persons.add(
        Person(person_id="PN-L", name="Varga", guest_number=1, created_ts=1.0, last_spoken_ts=None)
    )
    gallery = VoiceGallery(VoiceProfileStore(database), KvStore(database), base_config.people)
    await gallery.enrol(OWNER, [*OWNER_VOICES, MISHEARD])
    await gallery.enrol("PN-L", VARGA_VOICES)
    return gallery


@pytest.fixture
async def corrections(database: Database, gallery: VoiceGallery) -> SpeakerCorrectionStore:
    store = SpeakerCorrectionStore(database)
    await store.add(
        [
            SpeakerCorrection(
                segment_id="SG-7",
                start_ts=10.0,
                end_ts=12.5,
                attributed_id=OWNER,
                corrected_id="PN-L",
                turn_id="T-3",
                ts=20.0,
                score=0.8,
                embedding=MISHEARD.tolist(),
                applied_ts=None,
            )
        ]
    )
    return store


async def test_a_corrected_segment_moves_to_the_right_gallery(
    gallery: VoiceGallery, corrections: SpeakerCorrectionStore, database: Database, base_config
):
    before = gallery.scores(voice(DENIS))[OWNER]
    await IdentityPass(
        corrections,
        gallery,
        PersonStore(database),
        lambda: [],
        base_config.people,
        now=lambda: 30.0,
    ).run()
    assert len(gallery.embeddings(OWNER)) == len(OWNER_VOICES)
    assert len(gallery.embeddings("PN-L")) == len(VARGA_VOICES) + 1
    assert max(MISHEARD @ e for e in gallery.embeddings("PN-L")) == pytest.approx(1.0)
    assert gallery.scores(voice(DENIS))[OWNER] > before
    assert gallery.scores(MISHEARD)[OWNER] == pytest.approx(0.0, abs=1e-6)
    assert await corrections.pending() == []
    assert (await corrections.corrections())[0].applied_ts == 30.0


async def test_the_refit_bands_separate_same_and_different_speaker_scores(
    gallery: VoiceGallery, corrections: SpeakerCorrectionStore, database: Database, base_config
):
    bands = await IdentityPass(
        corrections, gallery, PersonStore(database), lambda: [], base_config.people
    ).run()
    same = [gallery.scores(e)[p] for p in (OWNER, "PN-L") for e in gallery.embeddings(p)]
    different = [
        gallery.scores(e)[q]
        for p, q in ((OWNER, "PN-L"), ("PN-L", OWNER))
        for e in gallery.embeddings(p)
    ]
    assert max(different) < bands.t_lo <= bands.t_hi <= min(same)
    assert bands.tie_margin == pytest.approx(base_config.people.tie_margin)
    reloaded = VoiceGallery(VoiceProfileStore(database), KvStore(database), base_config.people)
    await reloaded.load()
    assert reloaded.bands == bands


async def test_a_lead_of_a_misattribution_widens_the_tie_margin(
    gallery: VoiceGallery, database: Database, base_config
):
    store = SpeakerCorrectionStore(database)
    alike = np.asarray(voice(DENIS, 0.9, towards=VARGA))
    correction = SpeakerCorrection(
        segment_id="SG-8",
        start_ts=10.0,
        end_ts=12.0,
        attributed_id=OWNER,
        corrected_id="PN-L",
        turn_id="T-3",
        ts=20.0,
        score=0.83,
        embedding=alike.tolist(),
        applied_ts=None,
    )
    await store.add([correction])
    prior = base_config.people.tie_margin
    bands = await IdentityPass(
        store, gallery, PersonStore(database), lambda: [], base_config.people
    ).run()
    scores = gallery.scores(alike)
    lead = scores[OWNER] - scores["PN-L"]
    assert lead > prior
    assert bands.tie_margin == pytest.approx((lead + 20 * prior) / 21)


async def test_each_person_with_five_embeddings_gets_an_unshrunk_band(
    gallery: VoiceGallery, database: Database, base_config
):
    bands = IdentityPass(
        SpeakerCorrectionStore(database),
        gallery,
        PersonStore(database),
        lambda: [],
        base_config.people,
    ).person_bands()
    assert set(bands) == {OWNER, "PN-L"}
    assert all(-1.0 <= value <= 1.0 for value in bands.values())
    embeddings = gallery.embeddings(OWNER)
    total = np.sum(embeddings, axis=0)
    same = [float(e @ (total - e) / np.linalg.norm(total - e)) for e in embeddings]
    different = [gallery.scores(e)[OWNER] for e in gallery.embeddings("PN-L")]
    assert bands[OWNER] == pytest.approx(_equal_error(same, different, base_config.people.t_lo))


async def test_run_stores_the_per_person_bands(
    gallery: VoiceGallery,
    corrections: SpeakerCorrectionStore,
    database: Database,
    base_config,
):
    bands = await IdentityPass(
        corrections, gallery, PersonStore(database), lambda: [], base_config.people
    ).run()
    assert set(bands.per_person) == {OWNER, "PN-L"}
    reloaded = VoiceGallery(VoiceProfileStore(database), KvStore(database), base_config.people)
    await reloaded.load()
    assert reloaded.bands.per_person == bands.per_person


async def test_run_deletes_every_unnamed_person_with_their_profile_and_keeps_the_named(
    gallery: VoiceGallery, database: Database, base_config
):
    persons = PersonStore(database)
    await persons.add(
        Person(person_id="PN-G", name=None, guest_number=4, created_ts=2.0, last_spoken_ts=None)
    )
    await gallery.enrol("PN-G", [voice(STRANGER)])
    await IdentityPass(
        SpeakerCorrectionStore(database), gallery, persons, lambda: [], base_config.people
    ).run()
    assert await persons.get("PN-G") is None
    assert not gallery.knows("PN-G")
    assert await VoiceProfileStore(database).get("PN-G") is None
    assert sorted(p.person_id for p in await persons.persons()) == ["PN-L", OWNER]
    assert gallery.knows("PN-L") and gallery.knows(OWNER)


async def test_run_keeps_an_unnamed_person_present_in_the_live_conversation(
    gallery: VoiceGallery, database: Database, base_config
):
    persons = PersonStore(database)
    guest = Person(person_id="PN-G", name=None, guest_number=4, created_ts=2.0, last_spoken_ts=None)
    await persons.add(guest)
    await gallery.enrol("PN-G", [voice(STRANGER)])
    await IdentityPass(
        SpeakerCorrectionStore(database), gallery, persons, lambda: [guest], base_config.people
    ).run()
    assert await persons.get("PN-G") == guest
    assert gallery.knows("PN-G")
