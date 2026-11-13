import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from jarvis.bus import EventBus
from jarvis.contracts import (
    ConversationEnded,
    PeoplePort,
    PeopleState,
    Person,
    SpeakerLabel,
    SpeakerLabelled,
    SpeechSegment,
    TurnRecord,
    TurnRecorded,
)
from jarvis.memory.kv_store import KvStore
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.memory.turn_log import TurnLog
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people import People
from jarvis.people.speaker_bands import SpeakerBands
from jarvis.people.voice_gallery import VoiceGallery
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.people.voices import (
    DENIS,
    VARGA,
    STRANGER,
    FakeSpeakerEmbedder,
    ToneEmbedder,
    samples,
    tone,
    voice,
)

VARGA_ROW = Person(
    person_id="PN-L", name="Varga", guest_number=1, created_ts=1.0, last_spoken_ts=None
)


class Room:
    """A running `People` on its own bus, with the labels it publishes."""

    def __init__(self, people: People, bus: EventBus):
        self.people = people
        self.bus = bus
        self._labelled = bus.subscribe(SpeakerLabelled)
        self._n = 0
        self.task: asyncio.Task | None = None

    async def say(
        self, utterance_id: str, vector: np.ndarray, seconds: float = 2.0
    ) -> SpeakerLabel:
        """Publishes one segment of `vector`, `seconds` long, and returns its label."""
        self._n += 1
        self.bus.publish(
            SpeechSegment(
                ts=float(self._n),
                utterance_id=utterance_id,
                segment_id=f"SG-{self._n}",
                start_ts=float(10 * self._n),
                end_ts=10 * self._n + seconds,
                samples=samples(vector),
            )
        )
        event = await asyncio.wait_for(anext(aiter(self._labelled)), 1.0)
        assert event.utterance_id == utterance_id
        return event.label

    def turn(self, speaker: str, utterance_id: str | None):
        """Publishes a recorded voice turn of `speaker`."""
        self.bus.publish(TurnRecorded(ts=0.0, record=record(speaker, utterance_id)))

    def end(self):
        """Publishes the end of the conversation."""
        self.bus.publish(
            ConversationEnded(
                ts=0.0, conversation_id="C-1", started_ts=0.0, ended_ts=1.0, n_turns=2
            )
        )


def record(speaker: str, utterance_id: str | None) -> TurnRecord:
    return TurnRecord(
        turn_id=f"T-{speaker}",
        conversation_id="C-1",
        speaker=speaker,
        channel="voice",
        t_start=0.0,
        t_end=1.0,
        text="hello",
        interrupted_at_fraction=None,
        latency_to_first_audio_ms=None,
        stt_mean_confidence=None,
        end_of_turn_mode=None,
        bridge_source=None,
        bridge_text=None,
        task_id=None,
        user_valence=None,
        user_arousal=None,
        affect_conf=None,
        created_ts=0.0,
        utterance_id=utterance_id,
    )


async def start(persons, voices, database, base_config, embedder) -> Room:
    bus = EventBus(asyncio.get_running_loop())
    store = SimpleNamespace(
        persons=persons,
        voices=voices,
        kv=KvStore(database),
        database=database,
        lexicon=LexiconStore(database),
        turns=TurnLog(database, FakeEmbedder()),
    )
    people = People(store, bus, embedder, owner("Denis", persons), base_config)
    await people.load()
    room = Room(people, bus)
    room.task = asyncio.create_task(people.run())
    await asyncio.sleep(0)
    return room


@pytest.fixture
async def room(
    persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery, database, base_config
):
    await gallery.enrol(OWNER, [voice(DENIS)])
    await persons.add(VARGA_ROW)
    await gallery.enrol("PN-L", [voice(VARGA)])
    room = await start(persons, voices, database, base_config, FakeSpeakerEmbedder())
    yield room
    room.task.cancel()


def test_people_satisfies_the_port(room: Room):
    port: PeoplePort = room.people
    assert port is room.people


async def test_two_voices_label_as_two_different_people(room: Room, persons: PersonStore):
    denis = await room.say("U-1", voice(DENIS, 0.95))
    varga = await room.say("U-1", voice(VARGA, 0.8))
    assert (denis.person_id, denis.display, denis.band) == (OWNER, "Denis", "known")
    assert (varga.person_id, varga.display, varga.band) == ("PN-L", "Varga", "known")
    assert varga.score == pytest.approx(0.8)
    assert [p.person_id for p in room.people.roster] == [OWNER, "PN-L"]
    assert [lb.segment_id for lb in room.people.labels("U-1")] == ["SG-1", "SG-2"]
    assert (await persons.get("PN-L")).last_spoken_ts == 22.0


async def test_a_known_voice_updates_its_profile(room: Room, voices: VoiceProfileStore):
    await room.say("U-1", voice(DENIS, 0.95))
    assert (await voices.get(OWNER)).n_updates == 1


async def test_a_tentative_voice_updates_nothing(room: Room, voices: VoiceProfileStore):
    before = await voices.get(OWNER)
    label = await room.say("U-1", voice(DENIS, 0.35))
    assert (label.person_id, label.band) == (OWNER, "tentative")
    assert await voices.get(OWNER) == before


async def test_a_temporary_guest_is_forgotten_at_conversation_end(room: Room, persons: PersonStore):
    guest = await room.say("U-1", voice(STRANGER))
    assert (guest.person_id, guest.display, guest.band) == (None, "Guest 2", "unknown")
    room.end()
    denis = await room.say("U-2", voice(DENIS))
    assert [p.person_id for p in room.people.roster] == [OWNER]
    assert room.people.labels("U-1") == []
    assert sorted(p.person_id for p in await persons.persons()) == ["PN-L", OWNER]
    assert denis.band == "known"


async def test_a_guest_held_in_conversation_is_kept_and_renamed(
    room: Room, persons: PersonStore, voices: VoiceProfileStore
):
    guest = await room.say("U-1", voice(STRANGER))
    room.turn("user", "U-1")
    room.turn("assistant", None)
    kept = await room.say("U-2", voice(STRANGER, 0.9))
    assert (kept.display, kept.band) == ("Guest 2", "known")
    stored = await persons.get(kept.person_id)
    assert (stored.name, stored.guest_number) == (None, 2)
    assert await voices.get(kept.person_id) is not None
    named = await room.people.introduce(guest.display, "Sam")
    assert (named.person_id, named.name) == (kept.person_id, "Sam")
    assert (await room.say("U-3", voice(STRANGER))).display == "Sam"
    room.end()
    assert (await room.say("U-4", voice(STRANGER))).person_id == kept.person_id


async def test_a_guest_that_gives_a_name_is_kept(room: Room, persons: PersonStore):
    await room.say("U-1", voice(STRANGER))
    named = await room.people.introduce("Guest 2", "Sam")
    assert [p.name for p in room.people.roster] == ["Sam"]
    label = await room.say("U-2", voice(STRANGER))
    assert (label.person_id, label.display) == (named.person_id, "Sam")
    room.end()
    assert (await persons.get(named.person_id)).name == "Sam"


async def test_a_forgotten_person_is_heard_as_a_guest(room: Room, persons: PersonStore):
    assert await room.people.forget_person("Varga")
    assert await persons.get("PN-L") is None
    label = await room.say("U-1", voice(VARGA))
    assert (label.person_id, label.display, label.band) == (None, "Guest 1", "unknown")
    assert (label.start_ts, label.end_ts) == (10.0, 12.0)


async def test_without_an_embedder_every_segment_is_the_assumed_owner(
    persons: PersonStore, voices: VoiceProfileStore, database, base_config
):
    room = await start(persons, voices, database, base_config, None)
    label = await room.say("U-1", voice(STRANGER))
    assert (label.person_id, label.display, label.band, label.score) == (
        OWNER,
        "Denis",
        "assumed",
        None,
    )
    assert (label.start_ts, label.end_ts) == (10.0, 12.0)
    assert [p.person_id for p in room.people.roster] == [OWNER]
    room.task.cancel()


async def test_a_short_reply_inherits_the_track_of_its_speaker(room: Room):
    await room.say("U-1", voice(VARGA))
    reply = await room.say("U-1", voice(VARGA, 0.3, towards=STRANGER), seconds=0.8)
    assert (reply.person_id, reply.display) == ("PN-L", "Varga")
    assert [p.person_id for p in room.people.roster] == ["PN-L"]


async def test_a_known_short_interjection_labels_as_its_speaker_inside_another_track(
    room: Room,
):
    await room.say("U-1", voice(VARGA), seconds=2.5)
    owner = await room.say("U-1", voice(DENIS, 0.9), seconds=0.8)
    assert (owner.person_id, owner.band) == (OWNER, "known")
    assert len(room.people.snapshot().tracks) == 1


async def test_a_short_unknown_run_takes_the_current_tracks_label(room: Room):
    await room.say("U-1", voice(VARGA), seconds=2.5)
    stranger = await room.say("U-1", voice(STRANGER), seconds=0.6)
    assert (stranger.person_id, stranger.display) == ("PN-L", "Varga")
    assert len(room.people.snapshot().tracks) == 1


async def test_a_persons_own_threshold_keeps_a_weak_track_unassigned(room: Room):
    await room.people.gallery.set_bands(
        SpeakerBands(t_hi=0.45, t_lo=0.25, tie_margin=0.03, per_person={"PN-L": 0.60})
    )
    label = await room.say("U-1", voice(VARGA, 0.5), seconds=2.0)
    assert label.person_id is None


@pytest.fixture
async def fresh(persons: PersonStore, voices: VoiceProfileStore, database, base_config):
    room = await start(persons, voices, database, base_config, FakeSpeakerEmbedder())
    yield room
    room.task.cancel()


async def test_the_first_voice_is_the_assumed_owner_until_it_enrols(
    fresh: Room, voices: VoiceProfileStore
):
    first = await fresh.say("U-1", voice(DENIS), seconds=4.8)
    short = await fresh.say("U-1", voice(DENIS, 0.3, towards=STRANGER), seconds=0.9)
    assert [(lb.person_id, lb.band) for lb in (first, short)] == [(OWNER, "assumed")] * 2
    fresh.turn("user", "U-1")
    fresh.turn("assistant", None)
    guest = await fresh.say("U-2", voice(VARGA), seconds=5.7)
    assert (guest.person_id, guest.display) == (None, "Guest 1")
    assert await voices.get(OWNER) is None
    enrolled = await fresh.say("U-3", voice(DENIS, 0.9), seconds=2.5)
    assert (enrolled.person_id, enrolled.band) == (OWNER, "known")
    assert len((await voices.get(OWNER)).embeddings) == 3


async def test_the_owner_enrols_across_a_split_of_its_voice(
    fresh: Room, voices: VoiceProfileStore
):
    await fresh.say("U-1", voice(DENIS), seconds=3.0)
    split = await fresh.say("U-1", voice(DENIS, 0.2, towards=STRANGER), seconds=3.0)
    assert (split.person_id, split.display) == (None, "Guest 1")
    merged = await fresh.say("U-1", voice(DENIS, 0.7, towards=STRANGER), seconds=3.0)
    assert (merged.person_id, merged.display) == (OWNER, "Denis")
    assert len((await voices.get(OWNER)).embeddings) == 3


async def test_a_correction_records_each_misattributed_segment(
    room: Room, database, persons: PersonStore
):
    store = SpeakerCorrectionStore(database)
    await room.say("U-1", voice(DENIS, 0.95))
    await room.say("U-1", voice(VARGA))
    varga = record("user", "U-1").model_copy(update={"turn_id": "T-9"})
    assert await room.people.correct_speaker("Nobody", varga) is None
    assert await room.people.correct_speaker("varga", varga) == 1
    [correction] = await store.pending()
    assert (correction.segment_id, correction.attributed_id, correction.corrected_id) == (
        "SG-1",
        OWNER,
        "PN-L",
    )
    assert (correction.start_ts, correction.end_ts, correction.turn_id) == (10.0, 12.0, "T-9")
    assert correction.score == pytest.approx(0.95)
    assert np.asarray(correction.embedding) @ voice(DENIS, 0.95) == pytest.approx(1.0)


async def test_a_correction_after_a_restore_finds_the_labels_of_the_snapshot(
    room: Room, persons: PersonStore, voices: VoiceProfileStore, database, base_config
):
    await room.say("U-1", voice(DENIS, 0.95))
    await room.say("U-1", voice(VARGA, 0.8))
    state = PeopleState.model_validate_json(room.people.snapshot().model_dump_json())
    restored = await start(persons, voices, database, base_config, FakeSpeakerEmbedder())
    try:
        restored.people.restore(state)
        turn = record("user", "U-1").model_copy(update={"turn_id": "T-9"})
        assert await restored.people.correct_speaker("varga", turn) == 1
    finally:
        restored.task.cancel()


async def test_a_segment_of_two_voices_publishes_one_label_per_run(
    persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery, database, base_config
):
    await gallery.enrol(OWNER, [voice(DENIS)])
    await persons.add(VARGA_ROW)
    await gallery.enrol("PN-L", [voice(VARGA)])
    room = await start(persons, voices, database, base_config, ToneEmbedder())
    audio = np.concatenate([tone(DENIS, 4.0), tone(VARGA, 3.0)])
    room.bus.publish(
        SpeechSegment(
            ts=1.0,
            utterance_id="U-1",
            segment_id="SG-1",
            start_ts=100.0,
            end_ts=107.0,
            samples=audio,
        )
    )
    first = (await asyncio.wait_for(anext(aiter(room._labelled)), 5.0)).label
    second = (await asyncio.wait_for(anext(aiter(room._labelled)), 5.0)).label
    room.task.cancel()
    assert [(lb.segment_id, lb.person_id) for lb in (first, second)] == [
        ("SG-1.0", OWNER),
        ("SG-1.1", "PN-L"),
    ]
    assert first.start_ts == 100.0
    assert first.end_ts == second.start_ts == pytest.approx(104.0, abs=0.5)
    assert second.end_ts == pytest.approx(107.0)
    assert room.people.labels("U-1") == [first, second]
