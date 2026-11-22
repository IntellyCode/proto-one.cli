import asyncio
import time

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import (
    ConversationEnded,
    FinalTranscript,
    PartialTranscript,
    Person,
    SpeakerLabel,
    SpeakerLabelled,
    SpeechSegment,
    TurnRecorded,
    Word,
)
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.people.display import display
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster
from jarvis.people.segment_splitter import SegmentSplitter
from jarvis.people.speaker_embedder import SAMPLE_RATE
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery

KEPT_PARTIALS = 8
SENTENCE_MARKS = (".", "?", "!")
ADDRESSEE_LEAD_S = 1.0
COVER_S = 0.2
SETTLE_S = 1.5


class SpeakerLabeller:
    """Labels each complete sentence of an utterance from the sentence's own audio.

    The labeller keeps the latest words and the speech segments of each open utterance, at most
    `KEPT_PARTIALS` utterances, and the person Jarvis last addressed from `TurnRecorded`: an
    assistant turn's `addressee_id`, or the person of the latest user turn when the assistant
    turn names none, with the assistant turn's end. A sentence ends at a word ending in `.`, `?`
    or `!`, at the word's end when no word follows and at the midpoint of the gap to the next
    word otherwise. After every segment, partial and final transcript, each sentence whose last
    word lies inside the segments received so far is labelled once. Its audio is the parts of
    the utterance's segments between the end of the previous sentence and its own end, joined
    across every pause inside it, and its embedding is computed on a worker thread. The label
    carries the sentence's segment id (the id of its first segment, with a `.k` suffix when that
    id is taken), the span from the first sample to the last, and enters the roster with the
    sentence's embedding. Words after the last sentence end, and sentences that identify nobody,
    stay unlabelled; their words belong to the nearest labelled sentence in the turn. A sentence
    is complete when its last word ends within `COVER_S` seconds of the audio received, and a
    sentence end within `COVER_S` seconds of the previous one is the same sentence.
    The bus delivers an utterance's segments before its final, so at the final every sentence
    its segments cover is labelled, with the part of a sentence beyond the audio received taken
    as it stands, and `settled()` returns at once; it returns after `SETTLE_S` seconds when the
    final has not arrived.
    A sentence's normalised embedding is first scored against the voice gallery: a sentence the
    gallery recognises as a person at that person's known floor and tie margin labels as that
    person with that person's band, joins the track assigned to them, opening one for a long
    sentence that has none, and adds its embedding to their profile. Next, a sentence under
    `short_run_s` seconds that starts from `ADDRESSEE_LEAD_S` seconds before to `stale_track_s`
    seconds after the end of Jarvis's latest turn labels as the person that turn addressed, with
    that person's band, when the person has a profile and the sentence's score is the highest of
    every profile's score and reaches the person's assignment threshold; the tracks and the
    gallery stay as they are. Once the owner has a profile, a sentence under `short_run_s`
    seconds that starts more than `stale_track_s` seconds after the latest sentence, or that a
    profile outside the current track's person scores higher, labels as the gallery's best match,
    band `tentative`, when its score reaches that person's assignment threshold, and stays
    unlabelled below it.
    Every other sentence is placed on a track by the rules of `TrackAssigner`; a short sentence
    that matches no track stays unlabelled. Two tracks merge only when the gallery scores their
    means alike, and the tracks are assigned to the gallery's people at each person's assignment
    threshold. A sentence on a track with a person labels as that person, with the band of the
    track's score; its embedding goes to `VoiceGallery.update` and the person's latest speech
    moves to the sentence's end. A sentence on the unassigned first track while the owner has no
    profile labels as the owner with band `assumed`, until `Enrolment.enrol_owner` enrols the
    track, this sentence included, as the owner. A sentence of at least `short_run_s` seconds on
    another unassigned track labels as the track's temporary guest, band `unknown`, with the
    best score of the track; a shorter one stays unlabelled and creates no guest. With the
    splitter absent, every segment labels as the owner with band `assumed`. `ConversationEnded`
    clears the tracks, the temporary guests, the roster, the kept words, the kept segments and
    the addressed person.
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
        self._words: dict[str, list[Word]] = {}
        self._segments: dict[str, list[SpeechSegment]] = {}
        self._labelled_to: dict[str, tuple[float, float]] = {}
        self._finals: set[str] = set()
        self._settled: dict[str, asyncio.Event] = {}
        self._last_user: str | None = None
        self._addressed: tuple[str, float] | None = None

    async def settled(self, utterance_id: str) -> None:
        """Returns when every sentence of the utterance's final is labelled, or after `SETTLE_S`."""
        event = self._event(utterance_id)
        try:
            await asyncio.wait_for(event.wait(), SETTLE_S)
        except TimeoutError:
            logger.warning("Sentence labels of {} unsettled after {} s", utterance_id, SETTLE_S)

    def _event(self, utterance_id: str) -> asyncio.Event:
        event = self._settled.get(utterance_id)
        if event is None:
            event = self._settled[utterance_id] = asyncio.Event()
            if len(self._settled) > KEPT_PARTIALS * 4:
                del self._settled[next(iter(self._settled))]
        return event

    def _settle(self, utterance_id: str) -> None:
        """Releases `settled()` once the final is in and its covered sentences are labelled."""
        if utterance_id in self._finals:
            self._event(utterance_id).set()

    async def run(self) -> None:
        """Labels sentences and follows conversation ends until cancelled."""
        subscription = self._bus.subscribe(
            SpeechSegment, PartialTranscript, FinalTranscript, TurnRecorded, ConversationEnded
        )
        try:
            async for event in subscription:
                match event:
                    case SpeechSegment():
                        await self._hear(event)
                    case PartialTranscript() | FinalTranscript():
                        self._keep(event.utterance_id, event.words)
                        if isinstance(event, FinalTranscript):
                            self._finals.add(event.utterance_id)
                        await self._label_sentences(event.utterance_id)
                        self._settle(event.utterance_id)
                    case TurnRecorded():
                        self._follow(event)
                    case ConversationEnded():
                        self._end()
        finally:
            subscription.close()

    async def _hear(self, segment: SpeechSegment) -> None:
        if self._splitter is None:
            person, label = await self._assumed(segment)
            self._publish(segment.utterance_id, label, person, None)
            return
        held = self._segments.pop(segment.utterance_id, [])
        self._segments[segment.utterance_id] = [*held, segment]
        if len(self._segments) > KEPT_PARTIALS:
            self._labelled_to.pop(next(iter(self._segments)), None)
            del self._segments[next(iter(self._segments))]
        await self._label_sentences(segment.utterance_id)
        self._settle(segment.utterance_id)

    async def _label_sentences(self, utterance_id: str) -> None:
        """Labels each complete sentence of the utterance that its segments cover, once."""
        segments = self._segments.get(utterance_id)
        if self._splitter is None or not segments:
            return
        covered = max(segment.end_ts for segment in segments)
        done_ts, start_ts = self._labelled_to.get(utterance_id, (-np.inf, -np.inf))
        for word_end, cut in _sentence_ends(self._words.get(utterance_id, [])):
            if word_end <= done_ts + COVER_S:
                continue
            if word_end > covered + COVER_S and utterance_id not in self._finals:
                break
            await self._label_sentence(utterance_id, segments, start_ts, cut)
            done_ts, start_ts = word_end, cut
            self._labelled_to[utterance_id] = (done_ts, start_ts)
        self._segments[utterance_id] = [s for s in segments if s.end_ts > start_ts]

    async def _label_sentence(
        self, utterance_id: str, segments: list[SpeechSegment], start_ts: float, end_ts: float
    ) -> None:
        """Labels the sentence between `start_ts` and `end_ts` from the audio of `segments`."""
        parts = [
            (max(s.start_ts, start_ts), min(s.end_ts, end_ts), s)
            for s in segments
            if s.end_ts > start_ts and s.start_ts < end_ts
        ]
        audio = [
            s.samples[
                max(round((begin - s.start_ts) * SAMPLE_RATE), 0) : round(
                    (end - s.start_ts) * SAMPLE_RATE
                )
            ]
            for begin, end, s in parts
        ]
        if not any(len(clip) for clip in audio):
            return
        taken = {label.segment_id for label in self._roster.labels(utterance_id)}
        first = parts[0][2].segment_id
        segment_id = next(
            candidate
            for candidate in (first, *(f"{first}.{k}" for k in range(1, len(taken) + 2)))
            if candidate not in taken
        )
        sentence = parts[0][2].model_copy(
            update={
                "segment_id": segment_id,
                "start_ts": parts[0][0],
                "end_ts": parts[-1][1],
                "samples": np.concatenate(audio),
            }
        )
        [run] = await asyncio.to_thread(
            self._splitter.split, sentence.samples, sentence.start_ts, []
        )
        vector = run.vector / np.linalg.norm(run.vector)
        identified = await self._identify(sentence, vector)
        self._last_end = sentence.end_ts
        if identified is None:
            logger.info(
                "Speaker unknown: sentence {:.2f}-{:.2f}", sentence.start_ts, sentence.end_ts
            )
            return
        person, label = identified
        self._publish(utterance_id, label, person, vector)

    def _keep(self, utterance_id: str, words: list[Word]) -> None:
        self._words.pop(utterance_id, None)
        self._words[utterance_id] = words
        if len(self._words) > KEPT_PARTIALS:
            self._finals.discard(next(iter(self._words)))
            del self._words[next(iter(self._words))]

    def _follow(self, event: TurnRecorded) -> None:
        record = event.record
        if record.speaker == "user":
            self._last_user = record.person_id
            return
        person_id = record.addressee_id or self._last_user
        self._addressed = None if person_id is None else (person_id, record.t_end)

    def _publish(
        self,
        utterance_id: str,
        label: SpeakerLabel,
        person: Person,
        vector: np.ndarray | None,
    ) -> None:
        self._roster.record(utterance_id, label, person, vector)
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
            SpeakerLabelled(ts=time.time(), utterance_id=utterance_id, label=label)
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
    ) -> tuple[Person, SpeakerLabel] | None:
        """Returns the speaker of the sentence `segment`, or None when it identifies nobody."""
        seconds = len(segment.samples) / SAMPLE_RATE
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
        addressed = self._addressee(segment, seconds, vector)
        if addressed is not None:
            person_id, score = addressed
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
        if stale or self._outscored(vector, seconds):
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
            return None
        if self._tracks.place(vector, seconds) is None:
            return None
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
            if seconds < self._short_run_s:
                return None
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
            band=self._gallery.band(score, person_id),
            score=score,
        )

    def _addressee(
        self, segment: SpeechSegment, seconds: float, vector: np.ndarray
    ) -> tuple[str, float] | None:
        """Returns the person Jarvis just addressed and the run's score, for a short reply."""
        if seconds >= self._short_run_s or self._addressed is None:
            return None
        person_id, turn_end = self._addressed
        if not -ADDRESSEE_LEAD_S <= segment.start_ts - turn_end <= self._stale_track_s:
            return None
        if not self._gallery.knows(person_id):
            return None
        scores = self._gallery.scores(vector)
        score = scores[person_id]
        if score < max(scores.values()) or score < self._gallery.low(person_id):
            return None
        return person_id, score

    def _outscored(self, vector: np.ndarray, seconds: float) -> bool:
        """Returns whether a profile other than the current track's person outscores them."""
        if seconds >= self._short_run_s or self._tracks.current is None:
            return False
        person_id = self._assignment()[self._tracks.current]
        if person_id is None:
            return False
        scores = self._gallery.scores(vector)
        return max(scores.values()) > scores[person_id]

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
        self._words.clear()
        self._segments.clear()
        self._labelled_to.clear()
        self._finals.clear()
        self._settled.clear()
        self._last_user = None
        self._addressed = None
        self._tracks.clear()
        self._enrolment.end()
        self._roster.clear()


def _sentence_ends(words: list[Word]) -> list[tuple[float, float]]:
    """Returns the end of each sentence in `words` as its last word's end and its wall-clock cut.

    The cut is the end of the last word, or the midpoint of the gap to the next word.
    """
    ends = []
    for index, word in enumerate(words):
        if not word.text.rstrip().endswith(SENTENCE_MARKS):
            continue
        following = words[index + 1] if index + 1 < len(words) else None
        cut = word.end_ts if following is None else (word.end_ts + following.start_ts) / 2
        ends.append((word.end_ts, cut))
    return ends
