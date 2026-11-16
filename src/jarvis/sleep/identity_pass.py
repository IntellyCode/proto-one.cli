import time
from collections.abc import Callable

import numpy as np
from loguru import logger

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import Person, SpeakerCorrection
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.people.speaker_bands import SpeakerBands
from jarvis.people.voice_gallery import VoiceGallery

PRIOR_N = 20
FALSE_KNOWN = 0.01
LEAD_QUANTILE = 0.9
MIN_PERSON_EMBEDDINGS = 5
GRID = np.linspace(-1.0, 1.0, 2001)


class IdentityPass:
    """The nightly pass that clears unnamed people and teaches the galleries and the bands.

    Every stored person without a name leaves first with their voice profile, the owner and the
    people `present` in the live conversation aside; their turns keep their text and read as an
    unnamed guest. Each pending correction moves its
    segment's embedding from the profile of the attributed person to the profile of the
    corrected person, which recomputes both centroids, and is marked applied. The bands are
    then fitted from two sets of scores. Same-speaker scores are each stored embedding against
    the centroid of the rest of its profile, and each corrected segment against its corrected
    person. Different-speaker scores are each stored embedding against every other person's
    centroid, and each corrected segment against its attributed person. `t_lo` is the threshold
    of equal error between the two sets, `t_hi` the different-speaker score that a fraction
    `FALSE_KNOWN` reaches, at `t_lo` or above, and the tie margin the `LEAD_QUANTILE` quantile of
    the leads by which corrected segments scored their attributed person above their corrected
    one. Each fitted value is the mean of the fit and the starting band of the `people` config,
    weighted by the scores behind the fit and by `PRIOR_N`. Each person with at least
    `MIN_PERSON_EMBEDDINGS` gallery embeddings also gets their own equal-error threshold,
    unshrunk. Time comes from `now`.
    """

    def __init__(
        self,
        corrections: SpeakerCorrectionStore,
        gallery: VoiceGallery,
        persons: PersonStore,
        present: Callable[[], list[Person]],
        people: PeopleConfig,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._corrections = corrections
        self._gallery = gallery
        self._persons = persons
        self._present = present
        self._prior = SpeakerBands(
            t_hi=people.t_hi, t_lo=people.t_lo, tie_margin=people.tie_margin
        )
        self._now = now

    async def run(self) -> SpeakerBands:
        """Deletes the unnamed people, applies the pending corrections and refits the bands.

        Returns:
            The fitted bands, which the gallery scores with from now on.
        """
        kept = {OWNER, *(person.person_id for person in self._present())}
        unnamed = [
            person.person_id
            for person in await self._persons.persons()
            if person.name is None and person.person_id not in kept
        ]
        for person_id in unnamed:
            await self._gallery.forget(person_id)
            await self._persons.delete(person_id)
        logger.info("Identity pass deleted {} unnamed people", len(unnamed))
        pending = await self._corrections.pending()
        for correction in pending:
            await self._gallery.move(
                _vector(correction), correction.attributed_id, correction.corrected_id
            )
        await self._corrections.applied(pending, self._now())
        bands = self._fit(await self._corrections.corrections()).model_copy(
            update={"per_person": self.person_bands()}
        )
        await self._gallery.set_bands(bands)
        logger.info(
            "Identity pass moved {} segments; bands t_hi {:.3f}, t_lo {:.3f}, tie margin "
            "{:.3f}, {} per-person bands",
            len(pending),
            bands.t_hi,
            bands.t_lo,
            bands.tie_margin,
            len(bands.per_person),
        )
        return bands

    def person_bands(self) -> dict[str, float]:
        """Returns each person's equal-error threshold from their own gallery embeddings.

        A person with at least `MIN_PERSON_EMBEDDINGS` gallery embeddings gets the threshold of
        equal error between their embeddings scored against the rest of their profile and every
        other person's embeddings scored against their centroid.
        """
        person_ids = self._gallery.person_ids
        bands = {}
        for person_id in person_ids:
            embeddings = self._gallery.embeddings(person_id)
            if len(embeddings) < MIN_PERSON_EMBEDDINGS:
                continue
            total = np.sum(embeddings, axis=0)
            same = [
                float(embedding @ (total - embedding) / np.linalg.norm(total - embedding))
                for embedding in embeddings
            ]
            impostors = [
                self._gallery.scores(embedding)[person_id]
                for other in person_ids
                if other != person_id
                for embedding in self._gallery.embeddings(other)
            ]
            bands[person_id] = _equal_error(same, impostors, self._prior.t_lo)
        return bands

    def _fit(self, corrections: list[SpeakerCorrection]) -> SpeakerBands:
        same, different, leads = [], [], []
        for person_id in self._gallery.person_ids:
            embeddings = self._gallery.embeddings(person_id)
            total = np.sum(embeddings, axis=0)
            for embedding in embeddings:
                if len(embeddings) > 1:
                    rest = total - embedding
                    same.append(float(embedding @ rest / np.linalg.norm(rest)))
                scores = self._gallery.scores(embedding)
                different += [s for other, s in scores.items() if other != person_id]
        for correction in corrections:
            scores = self._gallery.scores(_vector(correction))
            if correction.corrected_id in scores:
                same.append(scores[correction.corrected_id])
            if correction.attributed_id in scores:
                different.append(scores[correction.attributed_id])
            if correction.corrected_id in scores and correction.attributed_id in scores:
                lead = scores[correction.attributed_id] - scores[correction.corrected_id]
                if lead > 0:
                    leads.append(lead)
        prior = self._prior
        t_lo = _shrink(
            _equal_error(same, different, prior.t_lo), min(len(same), len(different)), prior.t_lo
        )
        t_hi = _shrink(
            float(np.quantile(different, 1.0 - FALSE_KNOWN)) if different else prior.t_hi,
            len(different),
            prior.t_hi,
        )
        tie = _shrink(
            float(np.quantile(leads, LEAD_QUANTILE)) if leads else prior.tie_margin,
            len(leads),
            prior.tie_margin,
        )
        return SpeakerBands(t_hi=max(t_hi, t_lo), t_lo=t_lo, tie_margin=tie)


def _vector(correction: SpeakerCorrection) -> np.ndarray:
    return np.asarray(correction.embedding, dtype=np.float32)


def _equal_error(same: list[float], different: list[float], prior: float) -> float:
    if not same or not different:
        return prior
    misses = (np.asarray(same)[None, :] < GRID[:, None]).mean(axis=1)
    false = (np.asarray(different)[None, :] >= GRID[:, None]).mean(axis=1)
    gap = np.abs(misses - false)
    return float(np.median(GRID[gap == gap.min()]))


def _shrink(fit: float, n: int, prior: float) -> float:
    return (n * fit + PRIOR_N * prior) / (n + PRIOR_N)
