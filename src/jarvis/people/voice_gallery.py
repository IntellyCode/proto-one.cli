import time
from collections.abc import Callable

import numpy as np

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import IdentityBand, VoiceProfile
from jarvis.memory.kv_store import KvStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.speaker_bands import SpeakerBands
from jarvis.people.track_assigner import MIN_EVIDENCE_S

GALLERY_SIZE = 40
BANDS_KEY = "speaker_bands"
SAME_SEGMENT_COS = 0.999


class VoiceGallery:
    """The stored voices of the people Jarvis knows, scored against unit speaker embeddings.

    Each profile holds up to `GALLERY_SIZE` unit embeddings and their centroid, the normalised
    mean of the embeddings. A score is the cosine to a centroid, banded by each person's known
    floor and assignment threshold (`SpeakerBands.per_person`): the bands `IdentityPass` fitted,
    stored in the key-value store under `BANDS_KEY`, or the config's `t_hi`, `t_lo` and
    `tie_margin` until a fit exists. A segment of `MIN_EVIDENCE_S` seconds or more whose track
    scores `known` and leads the runner-up by `tie_margin` adds its embedding to the profile,
    replacing the embedding farthest from the centroid once the profile is full. `known` names the
    person a vector matches at their own floor and the tie margin. `move` takes a segment's
    embedding out of one profile and into another, and `remove` takes it out of one profile
    alone. Every change is written through
    `VoiceProfileStore`. Time comes from `now`.
    """

    def __init__(
        self,
        store: VoiceProfileStore,
        kv: KvStore,
        config: PeopleConfig,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._kv = kv
        self._now = now
        self._profiles: dict[str, VoiceProfile] = {}
        self.bands = SpeakerBands(
            t_hi=config.t_hi, t_lo=config.t_lo, tie_margin=config.tie_margin
        )

    async def load(self) -> None:
        """Loads every stored profile and the fitted bands."""
        self._profiles = {profile.person_id: profile for profile in await self._store.profiles()}
        fitted = await self._kv.get(BANDS_KEY)
        if fitted is not None:
            self.bands = SpeakerBands.model_validate_json(fitted)

    @property
    def person_ids(self) -> list[str]:
        """The ids of the people with a profile."""
        return list(self._profiles)

    def scores(self, vector: np.ndarray) -> dict[str, float]:
        """Returns the cosine of unit `vector` to the centroid of each person, by person id."""
        return {
            person_id: float(vector @ np.asarray(profile.centroid))
            for person_id, profile in self._profiles.items()
        }

    def low(self, person_id: str) -> float:
        """Returns the assignment threshold of `person_id`.

        A person with a fitted band takes the midpoint of `t_lo` and their known floor; every
        other person takes `t_lo`.
        """
        if person_id not in self.bands.per_person:
            return self.bands.t_lo
        return (self.bands.t_lo + self.high(person_id)) / 2

    def high(self, person_id: str) -> float:
        """Returns the known floor of `person_id`."""
        return max(self.bands.t_hi, self.bands.per_person.get(person_id, self.bands.t_hi))

    def lows(self) -> dict[str, float]:
        """Returns the assignment threshold of every person with a profile."""
        return {person_id: self.low(person_id) for person_id in self._profiles}

    def known(self, vector: np.ndarray) -> tuple[str, float, float] | None:
        """Returns the person the gallery recognises in `vector`.

        The person is recognised at their known floor and the tie margin. The tuple holds the
        person, the score and the runner-up's score.
        """
        scores = self.scores(vector)
        if not scores:
            return None
        ranked = sorted(scores, key=scores.get, reverse=True)
        best = ranked[0]
        runner_up = scores[ranked[1]] if len(ranked) > 1 else -1.0
        if scores[best] >= self.high(best) and scores[best] - runner_up >= self.bands.tie_margin:
            return best, scores[best], runner_up
        return None

    def knows(self, person_id: str) -> bool:
        """Returns whether `person_id` has a voice profile."""
        return person_id in self._profiles

    def embeddings(self, person_id: str) -> list[np.ndarray]:
        """Returns the unit embeddings of the profile of `person_id`, empty without a profile."""
        if person_id not in self._profiles:
            return []
        return list(np.asarray(self._profiles[person_id].embeddings, dtype=np.float32))

    def band(self, score: float, person_id: str | None = None) -> IdentityBand:
        """Returns the identity band of `score`; `person_id` gives that person's thresholds."""
        high = self.bands.t_hi if person_id is None else self.high(person_id)
        low = self.bands.t_lo if person_id is None else self.low(person_id)
        if score >= high:
            return "known"
        return "tentative" if score >= low else "unknown"

    async def set_bands(self, bands: SpeakerBands) -> None:
        """Scores with `bands` from now on and stores them under `BANDS_KEY`."""
        await self._kv.set(BANDS_KEY, bands.model_dump_json())
        self.bands = bands

    async def enrol(self, person_id: str, vectors: list[np.ndarray]) -> None:
        """Stores the profile of `person_id` from its latest `GALLERY_SIZE` unit `vectors`."""
        await self._put(person_id, np.stack(vectors[-GALLERY_SIZE:]), 0)

    async def update(
        self, person_id: str, vector: np.ndarray, seconds: float, score: float, runner_up: float
    ) -> None:
        """Adds unit `vector` of a segment `seconds` long to the profile of `person_id`.

        The vector enters for a segment of `MIN_EVIDENCE_S` seconds or more whose `score` is
        `known` and leads `runner_up` by `tie_margin`. `score` is the cosine of the segment's
        track to the person's centroid and `runner_up` the best cosine to any other person.
        """
        if (
            seconds < MIN_EVIDENCE_S
            or self.band(score, person_id) != "known"
            or score - runner_up < self.bands.tie_margin
        ):
            return
        await self._add(person_id, vector)

    async def move(self, vector: np.ndarray, from_id: str | None, to_id: str) -> None:
        """Moves the unit `vector` of one segment from the profile of `from_id` to `to_id`.

        `remove` takes the vector out of the profile of `from_id`, None for a temporary guest.
        The profile of `to_id` gains the vector, and a person without a profile enrols with it.
        """
        if from_id is not None:
            await self.remove(vector, from_id)
        if self.knows(to_id):
            await self._add(to_id, vector)
        else:
            await self.enrol(to_id, [vector])

    async def remove(self, vector: np.ndarray, person_id: str) -> None:
        """Takes the unit `vector` of one segment out of the profile of `person_id`.

        The profile drops its embedding of that segment when it holds one; a profile whose last
        embedding leaves is deleted, and its person stays without a voice until new clips
        arrive.
        """
        if not self.knows(person_id):
            return
        embeddings = np.asarray(self._profiles[person_id].embeddings, dtype=np.float32)
        kept = embeddings[embeddings @ vector < SAME_SEGMENT_COS]
        if len(kept) == 0:
            await self.forget(person_id)
        elif len(kept) < len(embeddings):
            await self._put(person_id, kept, self._profiles[person_id].n_updates + 1)

    async def forget(self, person_id: str) -> None:
        """Deletes the profile of `person_id`."""
        self._profiles.pop(person_id, None)
        await self._store.delete(person_id)

    async def _add(self, person_id: str, vector: np.ndarray) -> None:
        profile = self._profiles[person_id]
        embeddings = np.asarray(profile.embeddings, dtype=np.float32)
        if len(embeddings) < GALLERY_SIZE:
            embeddings = np.vstack([embeddings, vector])
        else:
            embeddings[np.argmin(embeddings @ np.asarray(profile.centroid))] = vector
        await self._put(person_id, embeddings, profile.n_updates + 1)

    async def _put(self, person_id: str, embeddings: np.ndarray, n_updates: int) -> None:
        mean = embeddings.mean(axis=0)
        profile = VoiceProfile(
            person_id=person_id,
            centroid=(mean / np.linalg.norm(mean)).tolist(),
            embeddings=embeddings.tolist(),
            n_updates=n_updates,
            updated_ts=self._now(),
        )
        await self._store.put(profile)
        self._profiles[person_id] = profile
