import numpy as np
import pytest

from jarvis.memory.kv_store import KvStore
from jarvis.memory.person_store import OWNER
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.speaker_bands import SpeakerBands
from jarvis.people.voice_gallery import BANDS_KEY, GALLERY_SIZE, VoiceGallery
from tests.people.voices import DENIS, DIM, VARGA, STRANGER, voice

LONG_S = 2.0


def scores_at(varga: float, denis: float) -> np.ndarray:
    """Returns the unit vector scoring `varga` to basis VARGA and `denis` to basis DENIS."""
    vector = np.zeros(DIM, dtype=np.float32)
    vector[VARGA] = varga
    vector[DENIS] = denis
    vector[STRANGER] = np.sqrt(1.0 - varga**2 - denis**2)
    return vector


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


async def test_a_person_band_never_falls_below_the_global_band(gallery: VoiceGallery):
    await gallery.set_bands(
        SpeakerBands(
            t_hi=0.29, t_lo=0.19, tie_margin=0.03, per_person={"owner": 0.11, "PN-L": 0.48}
        )
    )
    assert gallery.low("owner") == 0.19
    assert gallery.high("owner") == 0.29
    assert gallery.low("PN-L") == 0.48
    assert gallery.high("PN-L") == 0.48


async def test_known_needs_the_persons_floor_and_the_tie_margin(
    persons, varga_row, gallery: VoiceGallery
):
    await gallery.enrol(OWNER, [voice(DENIS)])
    await gallery.enrol("PN-L", [voice(VARGA)])
    await gallery.set_bands(
        SpeakerBands(t_hi=0.29, t_lo=0.19, tie_margin=0.03, per_person={"PN-L": 0.48})
    )
    assert gallery.known(scores_at(0.40, 0.0)) is None
    assert gallery.known(scores_at(0.52, 0.10)) == (
        "PN-L",
        pytest.approx(0.52),
        pytest.approx(0.10),
    )
    assert gallery.known(scores_at(0.52, 0.50)) is None


async def test_known_with_one_profile_uses_minus_one_as_runner_up(enrolled: VoiceGallery):
    person, score, runner_up = enrolled.known(voice(DENIS))
    assert (person, score, runner_up) == (OWNER, pytest.approx(1.0), -1.0)


async def test_band_of_a_person_uses_their_floor(gallery: VoiceGallery):
    await gallery.set_bands(
        SpeakerBands(t_hi=0.29, t_lo=0.19, tie_margin=0.03, per_person={"PN-L": 0.48})
    )
    assert [gallery.band(score) for score in (0.29, 0.19, 0.18)] == [
        "known",
        "tentative",
        "unknown",
    ]
    assert [gallery.band(score, "PN-L") for score in (0.48, 0.47)] == ["known", "unknown"]


async def test_stored_bands_without_per_person_load(gallery: VoiceGallery, kv: KvStore):
    await kv.set(BANDS_KEY, '{"t_hi":0.3,"t_lo":0.2,"tie_margin":0.03}')
    await gallery.load()
    assert gallery.bands.per_person == {}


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
