from jarvis.contracts import Person
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.guest_retention import DAY_S, GuestRetention
from jarvis.people.voice_gallery import VoiceGallery
from tests.people.voices import VARGA, STRANGER, voice

NOW = 100 * DAY_S


def guest(person_id: str, number: int, last_spoken_ts: float | None) -> Person:
    return Person(
        person_id=person_id,
        name=None,
        guest_number=number,
        created_ts=NOW - 60 * DAY_S,
        last_spoken_ts=last_spoken_ts,
    )


async def test_guests_silent_for_30_days_are_deleted(
    persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery, config
):
    await persons.add(guest("PN-OLD", 1, NOW - 31 * DAY_S))
    await persons.add(guest("PN-NEW", 2, NOW - 29 * DAY_S))
    await persons.add(guest("PN-MUTE", 3, None))
    await persons.rename("PN-OLD", "Varga")
    await gallery.enrol("PN-OLD", [voice(VARGA)])
    await gallery.enrol("PN-NEW", [voice(STRANGER)])
    deleted = await GuestRetention(persons, gallery, config).run(NOW)
    assert sorted(deleted) == ["PN-MUTE", "PN-OLD"]
    assert sorted(p.person_id for p in await persons.persons()) == ["PN-NEW", OWNER]
    assert await voices.get("PN-OLD") is None
    assert list(gallery.scores(voice(VARGA))) == ["PN-NEW"]


async def test_the_owner_stays_however_long_silent(persons: PersonStore, gallery, config):
    assert await GuestRetention(persons, gallery, config).run(NOW + 1000 * DAY_S) == []
    assert (await persons.get(OWNER)).name == "Denis"
