import asyncio
import time

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import (
    ConversationEnded,
    Person,
    SpeakerLabel,
    SpeakerLabelled,
    SpeechSegment,
)
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.people.display import display
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster
from jarvis.people.segment_splitter import SegmentSplitter
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery


class SpeakerLabeller:
    """Labels each `SpeechSegment` with its speaker and publishes `SpeakerLabelled`.

    With a splitter, the segment is cut into runs of one voice and the runs' embeddings are
    computed on a worker thread. A segment without a change of voice is one run labelled with the
    segment's id; a segment of several runs publishes one label per run, with the id
    `<segment_id>.<k>` and the run's span. Each run's normalised embedding is first scored
    against the voice gallery: a run the gallery recognises as a person at that person's known
    floor and tie margin labels as that person with that person's band, joins the track assigned
    to them, opening one for a long run that has none, and adds its embedding to their profile.
    Once the owner has a profile, a run under `short_run_s` seconds that starts more than
    `stale_track_s` seconds after the latest labelled run labels as the gallery's best match,
    band `tentative`, when its score reaches that person's assignment threshold; below every
    threshold it opens a track of its own. Every other run is placed on a track by the rules of
    `TrackAssigner`; a short run that matches no track labels as the current track without
    joining it. Two tracks merge only when
    the gallery scores their means alike, and the tracks are assigned to the gallery's people at
    each person's assignment threshold. A run on a track with a person labels as that person,
    with the band of the track's score; its embedding goes to `VoiceGallery.update` and the
    person's latest speech moves to the run's end. A run on the unassigned first track while the
    owner has no profile labels as the owner with band `assumed`, until
    `Enrolment.enrol_owner` enrols the track, this run included, as the owner. A run on another
    unassigned track labels as the track's temporary guest, band `unknown`, with the best score
    of the track. With the splitter absent, every segment labels as the owner with band
    `assumed`. Each label carries its run's span and enters the roster with the run's
    embedding. `ConversationEnded` clears the tracks, the temporary guests and the roster.
    """

    def __init__(
        self,
        bus: EventBus,
        splitter: SegmentSplitter | None,
        persons: PersonStore,
        gallery: VoiceGallery,
        tracks: TrackAssigner,
        roster: Roster,
        enrolment: Enrolment,
        config: PeopleConfig,
    ) -> None:
        self._bus = bus
        self._splitter = splitter
        self._persons = persons
        self._gallery = gallery
        self._tracks = tracks
        self._roster = roster
        self._enrolment = enrolment
        self._short_run_s = config.short_run_s
        self._stale_track_s = config.stale_track_s
        self._last_end: float | None = None

    async def run(self) -> None:
        """Labels segments and follows conversation ends until cancelled."""
        subscription = self._bus.subscribe(SpeechSegment, ConversationEnded)
        try:
            async for event in subscription:
                match event:
                    case SpeechSegment():
                        await self._label(event)
                    case ConversationEnded():
                        self._end()
        finally:
            subscription.close()

    async def _label(self, segment: SpeechSegment) -> None:
        if self._splitter is None:
            person, label = await self._assumed(segment)
            self._publish(segment, label, person, None)
            return
        runs = await asyncio.to_thread(self._splitter.split, segment.samples)
        for k, run in enumerate(runs):
            part = segment
            if len(runs) > 1:
                part = segment.model_copy(
                    update={
                        "segment_id": f"{segment.segment_id}.{k}",
                        "start_ts": segment.start_ts + run.start_s,
                        "end_ts": segment.start_ts + run.end_s,
                    }
                )
            vector = run.vector / np.linalg.norm(run.vector)
            person, label = await self._identify(part, vector)
            self._publish(segment, label, person, vector)
            self._last_end = part.end_ts

    def _publish(
        self,
        segment: SpeechSegment,
        label: SpeakerLabel,
        person: Person,
        vector: np.ndarray | None,
    ) -> None:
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
        recognised = self._gallery.known(vector)
        if recognised is not None:
            person_id, score, runner_up = recognised
            owners = self._assignment()
            own = [track for track, person in enumerate(owners) if person == person_id]
            self._tracks.join(own[0] if own else None, vector, seconds)
            self._merge()
            await self._gallery.update(person_id, vector, seconds, score, runner_up)
            await self._persons.spoke(person_id, segment.end_ts)
            person = self._roster.person(person_id) or await self._persons.get(person_id)
            return person, SpeakerLabel(
                segment_id=segment.segment_id,
                start_ts=segment.start_ts,
                end_ts=segment.end_ts,
                person_id=person_id,
                display=display(person),
                band=self._gallery.band(score, person_id),
                score=score,
            )
        stale = (
            seconds < self._short_run_s
            and self._last_end is not None
            and segment.start_ts - self._last_end > self._stale_track_s
            and self._gallery.knows(OWNER)
        )
        if stale:
            scores = self._gallery.scores(vector)
            best = max(scores, key=scores.get)
            if scores[best] >= self._gallery.low(best):
                await self._persons.spoke(best, segment.end_ts)
                person = self._roster.person(best) or await self._persons.get(best)
                return person, SpeakerLabel(
                    segment_id=segment.segment_id,
                    start_ts=segment.start_ts,
                    end_ts=segment.end_ts,
                    person_id=best,
                    display=display(person),
                    band="tentative",
                    score=scores[best],
                )
            self._tracks.open(vector, seconds)
            joined = False
        else:
            joined = self._tracks.place(vector, seconds) is not None
        if joined:
            self._merge()
        track = self._tracks.current
        scores = [self._gallery.scores(mean) for mean in self._tracks.means]
        person_id = self._assignment()[track]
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
        if joined and not enrolled:
            await self._gallery.update(person_id, vector, seconds, score, runner_up)
        await self._persons.spoke(person_id, segment.end_ts)
        person = self._roster.person(person_id) or await self._persons.get(person_id)
        return person, SpeakerLabel(
            segment_id=segment.segment_id,
            start_ts=segment.start_ts,
            end_ts=segment.end_ts,
            person_id=person_id,
            display=display(person),
            band=self._gallery.band(score, person_id),
            score=score,
        )

    def _assignment(self) -> list[str | None]:
        """Returns the person of each track at the people's assignment thresholds."""
        if not self._tracks.means:
            return []
        return self._tracks.assign(
            [self._gallery.scores(mean) for mean in self._tracks.means],
            self._gallery.bands.t_lo,
            self._gallery.lows(),
        )

    def _merge(self) -> None:
        """Merges the first two tracks the gallery scores alike."""
        merged = self._tracks.merge(self._gallery.scores)
        if merged is not None:
            self._enrolment.merge(*merged)

    def _end(self) -> None:
        self._last_end = None
        self._tracks.clear()
        self._enrolment.end()
        self._roster.clear()
