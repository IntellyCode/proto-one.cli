import numpy as np
import pytest

from jarvis.memory.kv_store import KvStore
from jarvis.memory.person_store import OWNER
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.speaker_bands import SpeakerBands
from jarvis.people.voice_gallery import GALLERY_SIZE, VoiceGallery
from tests.people.voices import DENIS, VARGA, voice

LONG_S = 2.0


@pytest.fixture
async def enrolled(persons, gallery: VoiceGallery) -> VoiceGallery:
    await gallery.enrol(OWNER, [voice(DENIS)])
    return gallery


def test_bands_follow_the_config(gallery: VoiceGallery):
    assert [gallery.band(score) for score in (0.45, 0.44, 0.25, 0.24)] == [
        "known",
        "tentative",
        "tentative",
        "unknown",
    ]


async def test_fitted_bands_are_stored_and_loaded(
    gallery: VoiceGallery, voices: VoiceProfileStore, kv: KvStore, config
):
    await gallery.set_bands(SpeakerBands(t_hi=0.5, t_lo=0.3, tie_margin=0.05))
    reloaded = VoiceGallery(voices, kv, config)
    await reloaded.load()
    assert reloaded.bands == SpeakerBands(t_hi=0.5, t_lo=0.3, tie_margin=0.05)
    assert [reloaded.band(score) for score in (0.5, 0.3, 0.29)] == [
        "known",
        "tentative",
        "unknown",
    ]


async def test_enrol_stores_the_profile_and_scores_by_centroid(
    enrolled: VoiceGallery, voices: VoiceProfileStore, kv: KvStore, config, persons
):
    profile = await voices.get(OWNER)
    assert (len(profile.embeddings), profile.n_updates, profile.updated_ts) == (1, 0, 50.0)
    assert enrolled.scores(voice(DENIS, 0.8)) == {OWNER: pytest.approx(0.8)}
    reloaded = VoiceGallery(voices, kv, config)
    await reloaded.load()
    assert reloaded.scores(voice(DENIS, 0.8)) == {OWNER: pytest.approx(0.8)}
    assert reloaded.person_ids == [OWNER]


async def test_a_tentative_score_updates_nothing(enrolled: VoiceGallery, voices: VoiceProfileStore):
    before = await voices.get(OWNER)
    await enrolled.update(OWNER, voice(DENIS, 0.35), LONG_S, 0.35, -1.0)
    assert await voices.get(OWNER) == before


async def test_a_known_score_within_the_tie_margin_updates_nothing(
    enrolled: VoiceGallery, voices: VoiceProfileStore
):
    before = await voices.get(OWNER)
    await enrolled.update(OWNER, voice(DENIS, 0.8), LONG_S, 0.8, 0.78)
    assert await voices.get(OWNER) == before


async def test_a_short_segment_updates_nothing(enrolled: VoiceGallery, voices: VoiceProfileStore):
    before = await voices.get(OWNER)
    await enrolled.update(OWNER, voice(DENIS, 0.8), 1.0, 0.9, 0.2)
    assert await voices.get(OWNER) == before


async def test_a_known_score_with_its_margin_adds_the_embedding(
    enrolled: VoiceGallery, voices: VoiceProfileStore
):
    await enrolled.update(OWNER, voice(DENIS, 0.8), LONG_S, 0.8, 0.2)
    profile = await voices.get(OWNER)
    assert (len(profile.embeddings), profile.n_updates) == (2, 1)
    assert np.linalg.norm(profile.centroid) == pytest.approx(1.0)
    assert enrolled.scores(voice(DENIS))[OWNER] < 1.0


async def test_a_full_profile_replaces_the_embedding_closest_to_the_centroid(
    persons, gallery: VoiceGallery, voices: VoiceProfileStore
):
    spread = [voice(DENIS, 0.9 + 0.01 * i) for i in range(GALLERY_SIZE - 1)]
    await gallery.enrol(OWNER, [*spread, voice(DENIS)])
    await gallery.update(OWNER, voice(DENIS, 0.75), LONG_S, 0.75, -1.0)
    profile = await voices.get(OWNER)
    assert len(profile.embeddings) == GALLERY_SIZE
    kept = sorted(round(e[DENIS], 2) for e in profile.embeddings)
    assert kept == [0.75, 0.9, 0.91, 0.92, 0.93, 0.94, 0.96, 0.97, 0.98, 1.0]


async def test_move_takes_the_segment_from_one_profile_to_another(
    persons, varga_row, gallery: VoiceGallery, voices: VoiceProfileStore
):
    misheard = voice(VARGA, 0.9)
    await gallery.enrol(OWNER, [voice(DENIS), misheard])
    await gallery.enrol("PN-L", [voice(VARGA)])
    before = gallery.scores(voice(DENIS))[OWNER]
    await gallery.move(misheard, OWNER, "PN-L")
    assert len(gallery.embeddings(OWNER)) == 1
    assert before < 1.0
    assert gallery.scores(voice(DENIS))[OWNER] == pytest.approx(1.0)
    assert len((await voices.get("PN-L")).embeddings) == 2
    await gallery.move(voice(DENIS), OWNER, "PN-L")
    assert not gallery.knows(OWNER)
    assert await voices.get(OWNER) is None


async def test_move_from_a_temporary_guest_enrols_the_corrected_person(
    persons, varga_row, gallery: VoiceGallery
):
    await gallery.move(voice(VARGA), None, "PN-L")
    assert gallery.scores(voice(VARGA)) == {"PN-L": pytest.approx(1.0)}


async def test_forget_deletes_the_profile(enrolled: VoiceGallery, voices: VoiceProfileStore):
    await enrolled.forget(OWNER)
    assert await voices.get(OWNER) is None
    assert enrolled.scores(voice(DENIS)) == {}
