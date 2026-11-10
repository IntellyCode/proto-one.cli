import asyncio

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import Person, SpeechSegment
from jarvis.people.roster import Roster
from jarvis.people.speaker_labeller import SpeakerLabeller


class Persons:
    """Stand-in for `PersonStore` that holds the owner."""

    async def get(self, person_id: str) -> Person:
        """Returns the owner."""
        return Person(
            person_id=person_id,
            name="Denis",
            guest_number=None,
            created_ts=0.0,
            last_spoken_ts=None,
        )


async def test_a_label_is_logged_with_its_segment_person_band_and_score():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    bus = EventBus(asyncio.get_running_loop())
    labeller = SpeakerLabeller(bus, None, Persons(), None, None, Roster(), None)
    segment = SpeechSegment(
        ts=0.0,
        utterance_id="U-1",
        segment_id="G-1",
        start_ts=10.0,
        end_ts=12.5,
        samples=np.zeros(16000, dtype=np.float32),
    )
    await labeller._label(segment)
    logger.remove(sink)
    assert lines == [
        "Speaker labelled: segment=G-1 10.00-12.50 person_id=owner display=Denis "
        "band=assumed score=None"
    ]
