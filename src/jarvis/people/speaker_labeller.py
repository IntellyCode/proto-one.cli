import asyncio
import time

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import (
    ConversationEnded,
    Person,
    SpeakerEmbedderPort,
    SpeakerLabel,
    SpeakerLabelled,
    SpeechSegment,
    TurnRecorded,
)
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.people.display import display
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery


class SpeakerLabeller:
    """Labels each `SpeechSegment` with its speaker and publishes `SpeakerLabelled`.

    With an embedder, the segment's embedding runs on a worker thread and, normalised, joins a
    track of the conversation by the rules of `TrackAssigner`; tracks whose pooled means agree
    merge; the tracks are assigned to the gallery's people. A segment on a track with a person
    labels as that person, with the band of the track's score; its embedding goes to
    `VoiceGallery.update` and the person's latest speech moves to the segment's end. A segment on
    the unassigned first track while the owner has no profile labels as the owner with band
    `assumed`, until `Enrolment.enrol_owner` enrols the track, this segment included, as the
    owner. A segment on another
    unassigned track labels as the track's temporary guest, band `unknown`, with the best score
    of the track. With the embedder absent, every segment labels as the owner with band
    `assumed`. Each label carries its segment's span and enters the roster with the segment's
    embedding.

    An assistant turn keeps every temporary guest heard in the utterance of the latest voiced
    user turn. `ConversationEnded` clears the tracks, the temporary guests and the roster.
    """

    def __init__(
        self,
        bus: EventBus,
        embedder: SpeakerEmbedderPort | None,
        persons: PersonStore,
        gallery: VoiceGallery,
        tracks: TrackAssigner,
        roster: Roster,
        enrolment: Enrolment,
    ):
        self._bus = bus
        self._embedder = embedder
        self._persons = persons
        self._gallery = gallery
        self._tracks = tracks
        self._roster = roster
        self._enrolment = enrolment
        self._utterance_id: str | None = None

    async def run(self):
        """Labels segments and follows turns and conversation ends until cancelled."""
        subscription = self._bus.subscribe(SpeechSegment, TurnRecorded, ConversationEnded)
        try:
            async for event in subscription:
                match event:
                    case SpeechSegment():
                        await self._label(event)
                    case TurnRecorded(record=record) if record.speaker == "user":
                        self._utterance_id = record.utterance_id
                    case TurnRecorded(record=record) if record.speaker == "assistant":
                        await self._keep_heard()
                    case ConversationEnded():
                        self._end()
        finally:
            subscription.close()

    async def _label(self, segment: SpeechSegment):
        if self._embedder is None:
            person, label = await self._assumed(segment)
            vector = None
        else:
            embedding = await asyncio.to_thread(self._embedder.embed, segment.samples)
            vector = embedding / np.linalg.norm(embedding)
            person, label = await self._identify(segment, vector)
        self._roster.record(segment.utterance_id, label, person, vector)
        logger.info(
            "Speaker labelled: segment={} {:.2f}-{:.2f} person_id={} display={} band={} score={}",
            label.segment_id,
            label.start_ts,
            label.end_ts,
            label.person_id,
            label.display,
            label.band,
            label.score,
        )
        self._bus.publish(
            SpeakerLabelled(ts=time.time(), utterance_id=segment.utterance_id, label=label)
        )

    async def _assumed(self, segment: SpeechSegment) -> tuple[Person, SpeakerLabel]:
        person = self._roster.person(OWNER) or await self._persons.get(OWNER)
        return person, SpeakerLabel(
            segment_id=segment.segment_id,
            start_ts=segment.start_ts,
            end_ts=segment.end_ts,
            person_id=OWNER,
            display=display(person),
            band="assumed",
            score=None,
        )

    async def _identify(
        self, segment: SpeechSegment, vector: np.ndarray
    ) -> tuple[Person, SpeakerLabel]:
        seconds = segment.end_ts - segment.start_ts
        track = self._tracks.place(vector, seconds)
        merged = self._tracks.merge()
        if merged is not None:
            self._enrolment.merge(*merged)
            track = self._tracks.current
        scores = [self._gallery.scores(mean) for mean in self._tracks.means]
        person_id = self._tracks.assign(scores, self._gallery.bands.t_lo)[track]
        enrolled = False
        if person_id is None and self._enrolment.owner_voice(track):
            enrolled = await self._enrolment.enrol_owner()
            if not enrolled:
                return await self._assumed(segment)
            scores = [self._gallery.scores(mean) for mean in self._tracks.means]
            person_id = OWNER
        own = scores[track]
        if person_id is None:
            guest = await self._enrolment.guest(track)
            score = max(own.values(), default=0.0)
            return guest, SpeakerLabel(
                segment_id=segment.segment_id,
                start_ts=segment.start_ts,
                end_ts=segment.end_ts,
                person_id=None,
                display=display(guest),
                band="unknown",
                score=score,
            )
        score = own[person_id]
        runner_up = max((s for p, s in own.items() if p != person_id), default=-1.0)
        if not enrolled:
            await self._gallery.update(person_id, vector, seconds, score, runner_up)
        await self._persons.spoke(person_id, segment.end_ts)
        person = self._roster.person(person_id) or await self._persons.get(person_id)
        return person, SpeakerLabel(
            segment_id=segment.segment_id,
            start_ts=segment.start_ts,
            end_ts=segment.end_ts,
            person_id=person_id,
            display=display(person),
            band=self._gallery.band(score),
            score=score,
        )

    async def _keep_heard(self):
        if self._utterance_id is None:
            return
        for label in self._roster.labels(self._utterance_id):
            if label.person_id is None and self._enrolment.temporary(label.display):
                self._roster.update(await self._enrolment.keep(label.display))

    def _end(self):
        self._tracks.clear()
        self._enrolment.end()
        self._roster.clear()
        self._utterance_id = None
