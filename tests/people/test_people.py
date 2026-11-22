import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from jarvis.bus import EventBus
from jarvis.contracts import (
    ConversationEnded,
    FinalTranscript,
    PartialTranscript,
    Person,
    SpeakerLabel,
    SpeakerLabelled,
    SpeechSegment,
    TurnRecord,
    TurnRecorded,
    Word,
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
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.people.voices import (
    ALEX,
    DIM,
    OTHER,
    STRANGER,
    VARGA,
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
        self._words: dict[str, list[Word]] = {}
        self.task: asyncio.Task | None = None

    async def say(
        self,
        utterance_id: str,
        vector: np.ndarray,
        seconds: float = 2.0,
        start_ts: float | None = None,
        mark: str = ".",
    ) -> SpeakerLabel | None:
        """Publishes one segment of `vector`, `seconds` long, as one word; returns its label.

        The segment starts at `start_ts`, or ten seconds after the previous segment's start. Its
        word ends in `mark`; without a sentence mark no label follows and None returns.
        """
        self._n += 1
        start = float(10 * self._n) if start_ts is None else start_ts
        words = self._words.setdefault(utterance_id, [])
        words.append(Word(text=f"ok{mark}", start_ts=start, end_ts=start + seconds))
        self.bus.publish(
            PartialTranscript(
                ts=float(self._n), utterance_id=utterance_id, text="ok", words=list(words)
            )
        )
        self.bus.publish(
            SpeechSegment(
                ts=float(self._n),
                utterance_id=utterance_id,
                segment_id=f"SG-{self._n}",
                start_ts=start,
                end_ts=start + seconds,
                samples=samples(vector, seconds),
            )
        )
        if not mark:
            return None
        event = await self.labelled()
        assert event.utterance_id == utterance_id
        return event.label

    async def labelled(self) -> SpeakerLabelled:
        """Returns the next `SpeakerLabelled` the room publishes."""
        return await asyncio.wait_for(anext(aiter(self._labelled)), 1.0)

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
    people = People(store, bus, embedder, owner("Alex", persons), base_config)
    await people.load()
    room = Room(people, bus)
    room.task = asyncio.create_task(people.run())
    await asyncio.sleep(0)
    return room


@pytest.fixture
async def room(
    persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery, database, base_config
):
    await gallery.enrol(OWNER, [voice(ALEX)])
    await persons.add(VARGA_ROW)
    await gallery.enrol("PN-L", [voice(VARGA)])
    room = await start(persons, voices, database, base_config, FakeSpeakerEmbedder())
    yield room
    room.task.cancel()


async def test_two_voices_label_as_two_different_people(room: Room, persons: PersonStore):
    alex = await room.say("U-1", voice(ALEX, 0.95))
    varga = await room.say("U-1", voice(VARGA, 0.8))
    assert (alex.person_id, alex.display, alex.band) == (OWNER, "Alex", "known")
    assert (varga.person_id, varga.display, varga.band) == ("PN-L", "Varga", "known")
    assert varga.score == pytest.approx(0.8)
    assert [p.person_id for p in room.people.roster] == [OWNER, "PN-L"]
    assert [lb.segment_id for lb in room.people.labels("U-1")] == ["SG-1", "SG-2"]
    assert (await persons.get("PN-L")).last_spoken_ts == 22.0


async def test_a_known_voice_updates_its_profile(room: Room, voices: VoiceProfileStore):
    await room.say("U-1", voice(ALEX, 0.95))
    assert (await voices.get(OWNER)).n_updates == 1


async def test_a_tentative_voice_updates_nothing(room: Room, voices: VoiceProfileStore):
    before = await voices.get(OWNER)
    label = await room.say("U-1", voice(ALEX, 0.35))
    assert (label.person_id, label.band) == (OWNER, "tentative")
    assert await voices.get(OWNER) == before


async def test_the_owner_below_his_fitted_floor_labels_tentative_and_a_guest_stays_a_guest(
    room: Room,
):
    await room.people.gallery.set_bands(
        SpeakerBands(t_hi=0.534, t_lo=0.278, tie_margin=0.042, per_person={OWNER: 0.6955})
    )
    alex = await room.say("U-1", voice(ALEX, 0.62))
    guest = await room.say("U-1", voice(ALEX, 0.18, towards=STRANGER))
    assert (alex.person_id, alex.display, alex.band) == (OWNER, "Alex", "tentative")
    assert (guest.person_id, guest.band) == (None, "unknown")
    assert guest.display.startswith("Guest ")


async def test_a_short_run_long_after_a_guest_labels_as_its_best_match(room: Room):
    await room.people.gallery.set_bands(
        SpeakerBands(t_hi=0.534, t_lo=0.278, tie_margin=0.042, per_person={OWNER: 0.6955})
    )
    await room.say("U-1", voice(ALEX, 0.95))
    await room.say("U-1", voice(STRANGER), seconds=2.5)
    late = 22.5 + 62 * 60
    alex = await room.say("U-2", voice(ALEX, 0.55, towards=STRANGER), 0.34, late)
    assert (alex.person_id, alex.display, alex.band) == (OWNER, "Alex", "tentative")


async def test_a_guest_stays_temporary_through_the_conversation(
    room: Room, persons: PersonStore, voices: VoiceProfileStore
):
    guest = await room.say("U-1", voice(STRANGER))
    room.turn("user", "U-1")
    room.turn("assistant", None)
    again = await room.say("U-2", voice(STRANGER, 0.9))
    assert (again.person_id, again.display) == (None, guest.display)
    assert sorted(p.person_id for p in await persons.persons()) == ["PN-L", OWNER]
    room.end()
    later = await room.say("U-3", voice(STRANGER))
    assert later.person_id is None


async def test_a_guest_that_gives_a_name_is_kept(room: Room, persons: PersonStore):
    await room.say("U-1", voice(STRANGER))
    named = await room.people.introduce("Sam", "Guest 2")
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
        "Alex",
        "assumed",
        None,
    )
    assert (label.start_ts, label.end_ts) == (10.0, 12.0)
    assert [p.person_id for p in room.people.roster] == [OWNER]
    room.task.cancel()


async def test_a_known_short_interjection_labels_as_its_speaker_inside_another_track(
    room: Room,
):
    await room.say("U-1", voice(VARGA), seconds=2.5)
    owner = await room.say("U-1", voice(ALEX, 0.9), seconds=0.8)
    assert (owner.person_id, owner.band) == (OWNER, "known")
    assert len(room.people.snapshot().tracks) == 1


async def test_a_short_reply_after_jarvis_spoke_to_the_owner_labels_as_the_owner(
    room: Room, voices: VoiceProfileStore
):
    await room.say("U-1", voice(VARGA), seconds=2.5, start_ts=0.0)
    before = await voices.get(OWNER)
    reply = record("assistant", None).model_copy(update={"addressee_id": OWNER, "t_end": 5.0})
    room.bus.publish(TurnRecorded(ts=0.0, record=reply))
    yes = await room.say("U-2", voice(ALEX, 0.35, towards=STRANGER), seconds=0.6, start_ts=6.0)
    assert (yes.person_id, yes.band) == (OWNER, "tentative")
    assert await voices.get(OWNER) == before


async def test_a_short_reply_over_the_end_of_jarvis_s_turn_labels_as_the_owner(room: Room):
    await room.say("U-1", voice(VARGA), seconds=2.5, start_ts=0.0)
    reply = record("assistant", None).model_copy(update={"addressee_id": OWNER, "t_end": 5.0})
    room.bus.publish(TurnRecorded(ts=0.0, record=reply))
    yes = await room.say("U-2", voice(ALEX, 0.35, towards=STRANGER), seconds=0.6, start_ts=4.5)
    assert (yes.person_id, yes.band) == (OWNER, "tentative")


async def test_a_profiled_guests_short_yes_keeps_the_guest(room: Room):
    await room.say("U-1", voice(ALEX), seconds=2.5, start_ts=0.0)
    await room.say("U-2", voice(VARGA), seconds=2.5, start_ts=3.0)
    reply = record("assistant", None).model_copy(update={"addressee_id": OWNER, "t_end": 6.0})
    room.bus.publish(TurnRecorded(ts=0.0, record=reply))
    yes = np.zeros(DIM, dtype=np.float32)
    yes[VARGA], yes[ALEX] = 0.42, 0.30
    yes[OTHER] = np.sqrt(1 - 0.42**2 - 0.30**2)
    label = await room.say("U-3", yes, seconds=0.6, start_ts=7.0)
    assert label.person_id == "PN-L", (label.person_id, label.band, label.score)


async def test_a_profiled_guests_first_short_yes_after_the_owner_is_not_the_owner(room: Room):
    await room.say("U-1", np.eye(DIM, dtype=np.float32)[ALEX], seconds=2.5, start_ts=0.0)
    reply = record("assistant", None).model_copy(update={"addressee_id": OWNER, "t_end": 5.0})
    room.bus.publish(TurnRecorded(ts=0.0, record=reply))
    yes = np.zeros(DIM, dtype=np.float32)
    yes[VARGA], yes[ALEX] = 0.42, 0.30
    yes[OTHER] = np.sqrt(1 - 0.42**2 - 0.30**2)
    label = await room.say("U-2", yes, seconds=0.6, start_ts=6.0)
    assert label.person_id == "PN-L", (label.person_id, label.band, label.score)


async def test_a_sentence_across_a_pause_is_labelled_once_from_all_its_audio(room: Room):
    assert await room.say("U-1", voice(ALEX), seconds=1.0, start_ts=0.0, mark="") is None
    label = await room.say("U-1", voice(ALEX), seconds=2.0, start_ts=4.0)
    assert (label.person_id, label.start_ts, label.end_ts) == (OWNER, 0.0, 6.0)
    assert room.people.labels("U-1") == [label]


async def test_an_unfinished_piece_between_two_owner_sentences_ends_in_the_owners_line(
    persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery, database, base_config
):
    await gallery.enrol(OWNER, [voice(ALEX)])
    await persons.add(VARGA_ROW)
    await gallery.enrol("PN-L", [voice(VARGA)])
    room = await start(persons, voices, database, base_config, ToneEmbedder())
    audio = [tone(ALEX, 3.0), tone(VARGA, 0.5), tone(ALEX, 3.0)]
    words = [
        Word(text="Hello.", start_ts=100.0, end_ts=103.0),
        Word(text="Uh", start_ts=103.2, end_ts=103.7),
        Word(text="try.", start_ts=104.0, end_ts=107.0),
    ]
    room.bus.publish(PartialTranscript(ts=0.5, utterance_id="U-1", text="", words=words))
    for n, (clip, begin) in enumerate(zip(audio, (100.0, 103.2, 104.0), strict=True)):
        room.bus.publish(
            SpeechSegment(
                ts=1.0,
                utterance_id="U-1",
                segment_id=f"SG-{n}",
                start_ts=begin,
                end_ts=begin + len(clip) / 16000,
                samples=clip,
            )
        )
    labels = [(await asyncio.wait_for(anext(aiter(room._labelled)), 5.0)).label for _ in range(2)]
    room.task.cancel()
    assert [lb.person_id for lb in labels] == [OWNER, OWNER]
    assert [p.person_id for p in room.people.roster] == [OWNER]


async def test_a_short_unmatched_sentence_is_unknown_and_creates_no_guest(room: Room):
    with pytest.raises(TimeoutError):
        await room.say("U-1", voice(STRANGER), seconds=0.6, start_ts=0.0)
    assert room.people.labels("U-1") == []
    assert [p.person_id for p in room.people.roster] == []


async def test_settled_returns_at_once_for_a_final_with_a_short_unmatched_sentence(room: Room):
    with pytest.raises(TimeoutError):
        await room.say("U-1", voice(STRANGER), seconds=0.6, start_ts=0.0)
    fin = FinalTranscript(
        ts=2.0, utterance_id="U-1", text="ok.", raw_text="ok.",
        words=[Word(text="ok.", start_ts=0.0, end_ts=0.6)], tokens=[], corrections=[],
        t_start=0.0, t_end=0.6, mean_confidence=None,
    )
    room.bus.publish(fin)
    await asyncio.wait_for(room.people.settled("U-1"), 0.5)
    assert room.people.labels("U-1") == []


@pytest.fixture
async def fresh(persons: PersonStore, voices: VoiceProfileStore, database, base_config):
    room = await start(persons, voices, database, base_config, FakeSpeakerEmbedder())
    yield room
    room.task.cancel()


async def test_the_first_voice_is_the_assumed_owner_until_it_enrols(
    fresh: Room, voices: VoiceProfileStore
):
    first = await fresh.say("U-1", voice(ALEX), seconds=4.8)
    short = await fresh.say("U-1", voice(ALEX, 0.3, towards=STRANGER), seconds=0.9)
    assert [(lb.person_id, lb.band) for lb in (first, short)] == [(OWNER, "assumed")] * 2
    fresh.turn("user", "U-1")
    fresh.turn("assistant", None)
    guest = await fresh.say("U-2", voice(VARGA), seconds=5.7)
    assert (guest.person_id, guest.display) == (None, "Guest 1")
    assert await voices.get(OWNER) is None
    enrolled = await fresh.say("U-3", voice(ALEX, 0.9), seconds=2.5)
    assert (enrolled.person_id, enrolled.band) == (OWNER, "known")
    assert len((await voices.get(OWNER)).embeddings) == 3


async def test_a_correction_records_each_misattributed_segment(
    room: Room, database, persons: PersonStore
):
    store = SpeakerCorrectionStore(database)
    await room.say("U-1", voice(ALEX, 0.95))
    await room.say("U-1", voice(VARGA))
    varga = record("user", "U-1").model_copy(update={"turn_id": "T-9"})
    assert await room.people.correct_speaker("Nobody", [varga]) is None
    assert await room.people.correct_speaker("varga", [varga]) == 1
    assert await store.pending() == []
    [correction] = await store.corrections()
    assert (correction.segment_id, correction.attributed_id, correction.corrected_id) == (
        "SG-1",
        OWNER,
        "PN-L",
    )
    assert (correction.start_ts, correction.end_ts, correction.turn_id) == (10.0, 12.0, "T-9")
    assert correction.score == pytest.approx(0.95)
    assert np.asarray(correction.embedding) @ voice(ALEX, 0.95) == pytest.approx(1.0)


async def test_turns_that_share_an_utterance_correct_its_segment_once(
    room: Room, database, persons: PersonStore
):
    store = SpeakerCorrectionStore(database)
    await room.say("U-1", voice(ALEX, 0.95))
    await room.say("U-1", voice(VARGA))
    first = record("user", "U-1").model_copy(update={"turn_id": "T-8"})
    second = record("user", "U-1").model_copy(update={"turn_id": "T-9"})
    assert await room.people.correct_speaker("varga", [first, second]) == 1
    [correction] = await store.corrections()
    assert (correction.segment_id, correction.turn_id) == ("SG-1", "T-8")


async def test_a_segment_of_two_voices_publishes_one_label_per_run(
    persons: PersonStore, voices: VoiceProfileStore, gallery: VoiceGallery, database, base_config
):
    await gallery.enrol(OWNER, [voice(ALEX)])
    await persons.add(VARGA_ROW)
    await gallery.enrol("PN-L", [voice(VARGA)])
    room = await start(persons, voices, database, base_config, ToneEmbedder())
    audio = np.concatenate([tone(ALEX, 4.0), tone(VARGA, 3.0)])
    words = [
        Word(text="I", start_ts=100.2, end_ts=100.4),
        Word(text="agree.", start_ts=100.5, end_ts=103.9),
        Word(text="So", start_ts=104.1, end_ts=104.3),
        Word(text="do.", start_ts=104.4, end_ts=106.9),
    ]
    room.bus.publish(
        PartialTranscript(ts=0.5, utterance_id="U-1", text="I agree. So do.", words=words)
    )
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
        ("SG-1", OWNER),
        ("SG-1.1", "PN-L"),
    ]
    assert first.start_ts == 100.0
    assert first.end_ts == second.start_ts == pytest.approx(104.0)
    assert second.end_ts == pytest.approx(106.9)
    assert room.people.labels("U-1") == [first, second]


async def test_a_profiled_guests_quick_yes_right_after_the_owner_keeps_the_guest(room: Room):
    await room.say("U-1", voice(ALEX), seconds=2.5, start_ts=0.0)
    yes = await room.say("U-1", voice(VARGA), seconds=0.3, start_ts=2.7)
    assert yes.person_id == "PN-L"


async def test_settled_returns_once_the_final_sentence_is_labelled(room: Room):
    words = [Word(text="Yes", start_ts=0.0, end_ts=2.0)]
    room.bus.publish(PartialTranscript(ts=1.0, utterance_id="U-1", text="Yes", words=words))
    room.bus.publish(
        SpeechSegment(
            ts=1.0, utterance_id="U-1", segment_id="SG-1", start_ts=0.0, end_ts=2.0,
            samples=samples(voice(ALEX), 2.0),
        )
    )
    await asyncio.sleep(0.05)
    fin = FinalTranscript(
        ts=2.0, utterance_id="U-1", text="Yes.", raw_text="Yes.",
        words=[Word(text="Yes.", start_ts=0.0, end_ts=2.0)], tokens=[], corrections=[],
        t_start=0.0, t_end=2.0, mean_confidence=None,
    )
    room.bus.publish(fin)
    runs = SpeakerRuns(room.people, owner())
    await runs.settled("U-1")
    [run] = runs.heard(fin).runs
    assert (run.person_id, run.band) == (OWNER, "known")


async def test_settled_returns_at_once_when_the_final_outruns_the_audio_received(room: Room):
    words = [Word(text="Jarvis, can you hear me?", start_ts=0.0, end_ts=2.0)]
    room.bus.publish(
        SpeechSegment(
            ts=1.0, utterance_id="U-1", segment_id="SG-1", start_ts=0.0, end_ts=1.0,
            samples=samples(voice(ALEX), 1.0),
        )
    )
    room.bus.publish(
        FinalTranscript(
            ts=2.0, utterance_id="U-1", text="Jarvis, can you hear me?",
            raw_text="Jarvis, can you hear me?", words=words, tokens=[], corrections=[],
            t_start=0.0, t_end=2.0, mean_confidence=None,
        )
    )
    await asyncio.wait_for(room.people.settled("U-1"), 0.5)


async def test_a_sentence_spanning_a_wake_segment_and_its_continuation_gets_one_speaker(
    room: Room,
):
    for n, (begin, end) in enumerate([(0.0, 1.2), (1.2, 2.4)]):
        room.bus.publish(
            SpeechSegment(
                ts=1.0, utterance_id="U-1", segment_id=f"SG-{n}", start_ts=begin, end_ts=end,
                samples=samples(voice(ALEX), end - begin),
            )
        )
    words = [
        Word(text="Jarvis,", start_ts=0.0, end_ts=0.6),
        Word(text="hear", start_ts=1.0, end_ts=1.5),
        Word(text="me?", start_ts=1.5, end_ts=2.4),
    ]
    room.bus.publish(
        FinalTranscript(
            ts=2.0, utterance_id="U-1", text="Jarvis, hear me?", raw_text="Jarvis, hear me?",
            words=words, tokens=[], corrections=[], t_start=0.0, t_end=2.4,
            mean_confidence=None,
        )
    )
    await asyncio.wait_for(room.people.settled("U-1"), 0.5)
    [label] = room.people.labels("U-1")
    assert (label.start_ts, label.end_ts) == (0.0, 2.4)


async def test_a_final_word_end_shifted_a_little_labels_no_sliver(room: Room):
    words = [
        Word(text="Hello", start_ts=0.0, end_ts=1.0), Word(text="there.", start_ts=1.0, end_ts=2.5)
    ]
    room.bus.publish(PartialTranscript(ts=1.0, utterance_id="U-1", text="", words=words))
    room.bus.publish(
        SpeechSegment(
            ts=1.0, utterance_id="U-1", segment_id="SG-1", start_ts=0.0, end_ts=2.6,
            samples=samples(voice(ALEX), 2.6),
        )
    )
    await room.labelled()
    shifted = [words[0], Word(text="there.", start_ts=1.0, end_ts=2.58)]
    room.bus.publish(
        FinalTranscript(
            ts=2.0, utterance_id="U-1", text="Hello there.", raw_text="Hello there.",
            words=shifted, tokens=[], corrections=[], t_start=0.0, t_end=2.58,
            mean_confidence=None,
        )
    )
    await room.people.settled("U-1")
    assert len(room.people.labels("U-1")) == 1
