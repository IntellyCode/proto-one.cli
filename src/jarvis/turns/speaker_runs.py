import asyncio

import numpy as np
from loguru import logger

from jarvis.contracts import (
    FinalTranscript,
    Heard,
    HeardRun,
    IdentityBand,
    PartialTranscript,
    PeoplePort,
    SpeakerLabel,
    Word,
)
from jarvis.memory.person_store import OWNER
from jarvis.people.display import display
from jarvis.people.owner_name import OwnerName
from jarvis.turns.final_slice import corrected_text, final_since

BANDS = ("known", "tentative", "assumed", "unknown")
KEPT_UTTERANCES = 1000
SENTENCE_MARKS = (".", "?", "!")
WRITTEN_WAIT_S = 1.5
SHORT_SENTENCE_S = 1.0


class SpeakerRuns:
    """The speakers of a voice turn and the people present, read from `people`.

    `heard()` joins the final transcript's words with the utterance's segment labels, and
    `partial()` joins a partial transcript's words with the labels so far. Each word belongs to
    the label whose span holds the word's midpoint, or to the label nearest the midpoint when no
    span holds it. A complete sentence of a final transcript (its last word ends in `.`, `?` or
    `!`) that no label holds forms a run of its own with no person, band `unknown`, and the
    display `Unknown`, when it lasts `SHORT_SENTENCE_S` seconds or more; a shorter one joins the
    run of the next word a label holds, else of the previous one, and stays `Unknown` when no
    label holds any word of the transcript. The unfinished words after the last sentence end join
    the nearest label's run. Consecutive words of one speaker form one `HeardRun`, with the
    speaker's
    person and display, the weakest band of its labels in the order known, tentative, assumed,
    unknown, the span of its words, and the summed length of its labels' segments. A temporary
    guest's run carries the guest's temporary person id from the roster. A run's text is its
    words with the lexicon's corrections applied; a turn of one run carries the transcript's text
    and span whole. A transcript without labels or without words is one run of the owner,
    displayed by the label of `owner` at the run, band `assumed`, as is `owner_heard()`. The
    `Heard` of each of the latest `KEPT_UTTERANCES` utterances built by `heard()` stays for
    `of()`, which the owner checks read a turn's own speakers from. `join()` keeps the runs of
    several turns, in order, under one utterance for `with_held()`, which the mind reads, and
    `of()` keeps each turn's own runs.
    `piece()` returns the runs of the words after a time without keeping them; `cover()` keeps
    the runs a turn's words cover, which `covered()` returns and the owner checks judge, and
    `labelled()` reads whether the labels hold the last complete sentence of a transcript.
    `settled()` returns once the people port has labelled every sentence of an utterance's final.
    `expect()` registers a turn whose record is still to be written with its settled speakers,
    `release()` marks it written, and `written()` returns once every expected turn is written, or
    after `WRITTEN_WAIT_S`; the owner checks await it before they read a turn or its runs.
    `present()` lists the labels of the people present, and `bands()` the identity band of each
    speaker of the latest built turn, by person id. `short_run_s` is the length in seconds under
    which a run counts as short.
    """

    def __init__(self, people: PeoplePort, owner: OwnerName, short_run_s: float = 1.5):
        self._people = people
        self.short_run_s = short_run_s
        self._owner = owner
        self._latest: tuple[str, Heard] | None = None
        self._kept: dict[str, Heard] = {}
        self._joined: dict[str, Heard] = {}
        self._covered: dict[str, Heard] = {}
        self._writing: dict[str, asyncio.Event] = {}

    def heard(self, final: FinalTranscript) -> Heard:
        """Returns the runs of `final` and keeps them as the utterance's `Heard`."""
        heard = self._runs(final, final.t_start, final.t_end)
        self._latest = (final.utterance_id, heard)
        _keep(self._kept, final.utterance_id, heard)
        return heard

    def piece(self, final: FinalTranscript, ts: float) -> Heard:
        """Returns the runs of the words of `final` that lie at or after `ts`, kept nowhere."""
        words = final_since(final, ts)
        return self._runs(words, words.t_start, words.t_end)

    def cover(self, turn_id: str, heard: Heard):
        """Keeps `heard`, every run of the words the turn `turn_id` covers, for the owner checks."""
        _keep(self._covered, turn_id, heard)

    def covered(self, turn_id: str) -> Heard | None:
        """Returns the runs of the words turn `turn_id` covers, or None."""
        return self._covered.get(turn_id)

    def labelled(self, final: FinalTranscript) -> bool:
        """Returns whether the labels hold the last sentence of `final`, when it is complete."""
        last = final.words[-1] if final.words else None
        if last is None or not last.text.rstrip().endswith(SENTENCE_MARKS):
            return True
        middle = (last.start_ts + last.end_ts) / 2
        return any(
            label.start_ts <= middle <= label.end_ts
            for label in self._people.labels(final.utterance_id)
        )

    def join(self, utterance_id: str, heards: list[Heard]) -> Heard:
        """Returns the runs of `heards`, in order, kept as what the mind hears at `utterance_id`."""
        heard = Heard(runs=[run for heard in heards for run in heard.runs])
        _keep(self._joined, utterance_id, heard)
        return heard

    def with_held(self, utterance_id: str | None) -> Heard | None:
        """Returns the joined `Heard` of `utterance_id`, else its kept `Heard`, or None."""
        if utterance_id is None:
            return None
        return self._joined.get(utterance_id) or self._kept.get(utterance_id)

    def seed(self, utterance_id: str, heard: Heard):
        """Keeps `heard` as the runs of `utterance_id`, for the owner checks to read."""
        _keep(self._kept, utterance_id, heard)

    async def settled(self, utterance_id: str) -> None:
        """Returns when every sentence of the utterance's final transcript is labelled."""
        await self._people.settled(utterance_id)

    def expect(self, turn_id: str) -> None:
        """Registers `turn_id` as a turn whose record is still to be written."""
        self._writing[turn_id] = asyncio.Event()

    def release(self, turn_id: str) -> None:
        """Marks the record of `turn_id` as written."""
        event = self._writing.pop(turn_id, None)
        if event is not None:
            event.set()

    async def written(self) -> None:
        """Returns once every expected turn is written, or after `WRITTEN_WAIT_S`."""
        events = list(self._writing.values())
        if not events:
            return
        try:
            await asyncio.wait_for(
                asyncio.gather(*(event.wait() for event in events)), WRITTEN_WAIT_S
            )
        except TimeoutError:
            logger.warning("Turn records still unwritten after {} s", WRITTEN_WAIT_S)

    def partial(self, partial: PartialTranscript) -> Heard:
        """Returns the runs of `partial`, the utterance's words so far."""
        words = partial.words
        return self._runs(partial, words[0].start_ts if words else partial.ts, partial.ts)

    def owner_heard(self, text: str, ts: float, typed: bool = False) -> Heard:
        """Returns `text` at `ts` as one run of the owner, marked `typed` when typed."""
        run = self._owner_run(text, ts, ts).model_copy(update={"typed": typed})
        return Heard(runs=[run], typed=typed)

    def of(self, utterance_id: str | None) -> Heard | None:
        """Returns the kept `Heard` of `utterance_id`, or None."""
        return self._kept.get(utterance_id) if utterance_id is not None else None

    def present(self) -> list[str]:
        """Returns the labels of the people present, in order of first speech."""
        return [display(person) for person in self._people.roster]

    def bands(self) -> dict[str, IdentityBand]:
        """Returns the identity band of each speaker of the latest built turn, by person id.

        A person with a `known` run counts as `known`.
        """
        runs = [] if self._latest is None else self._latest[1].runs
        bands: dict[str, IdentityBand] = {}
        for run in runs:
            if run.person_id is None:
                continue
            if run.band == "known" or run.person_id not in bands:
                bands[run.person_id] = run.band
        return bands

    def _runs(
        self, transcript: FinalTranscript | PartialTranscript, t_start: float, t_end: float
    ) -> Heard:
        labels = self._people.labels(transcript.utterance_id)
        groups: list[tuple[list[SpeakerLabel], list[Word], bool]] = []
        if labels:
            assigned = _labels(labels, transcript.words)
            unknown = (
                _unknown(labels, transcript.words, assigned)
                if isinstance(transcript, FinalTranscript)
                else [False] * len(transcript.words)
            )
            for word, label, lost in zip(transcript.words, assigned, unknown, strict=True):
                same = lost or groups[-1][0][-1].display == label.display if groups else False
                if groups and groups[-1][2] == lost and same:
                    groups[-1][0].append(label)
                    groups[-1][1].append(word)
                else:
                    groups.append(([label], [word], lost))
        if len(groups) > 1:
            runs = [
                self._run(
                    group,
                    corrected_text(words, transcript),
                    words[0].start_ts,
                    words[-1].end_ts,
                    lost,
                )
                for group, words, lost in groups
            ]
        elif groups:
            runs = [self._run(groups[0][0], transcript.text, t_start, t_end, groups[0][2])]
        else:
            runs = [self._owner_run(transcript.text, t_start, t_end)]
        return Heard(runs=runs)

    def _run(
        self,
        labels: list[SpeakerLabel],
        text: str,
        start_ts: float,
        end_ts: float,
        unknown: bool = False,
    ) -> HeardRun:
        """Returns the run of one speaker's `labels`, with the weakest of their bands.

        An `unknown` run carries the display `Unknown`, no person and band `unknown`.
        """
        if unknown:
            return HeardRun(
                person_id=None,
                display="Unknown",
                band="unknown",
                text=text,
                start_ts=start_ts,
                end_ts=end_ts,
            )
        person_id = labels[0].person_id
        if person_id is None:
            person_id = next(
                person.person_id
                for person in self._people.roster
                if display(person) == labels[0].display
            )
        return HeardRun(
            person_id=person_id,
            display=labels[0].display,
            band=max((label.band for label in labels), key=BANDS.index),
            text=text,
            start_ts=start_ts,
            end_ts=end_ts,
            speech_s=sum(
                {label.segment_id: label.end_ts - label.start_ts for label in labels}.values()
            ),
        )

    def _owner_run(self, text: str, start_ts: float, end_ts: float) -> HeardRun:
        return HeardRun(
            person_id=OWNER,
            display=self._owner.label,
            band="assumed",
            text=text,
            start_ts=start_ts,
            end_ts=end_ts,
        )


def _keep(kept: dict[str, Heard], utterance_id: str, heard: Heard):
    """Keeps `heard` as the latest entry of `kept`, at most `KEPT_UTTERANCES` entries."""
    kept.pop(utterance_id, None)
    kept[utterance_id] = heard
    if len(kept) > KEPT_UTTERANCES:
        del kept[next(iter(kept))]


def _labels(labels: list[SpeakerLabel], words: list[Word]) -> list[SpeakerLabel]:
    """Returns for each word the label whose span holds its midpoint, or the nearest label."""
    starts = np.array([label.start_ts for label in labels])
    ends = np.array([label.end_ts for label in labels])
    midpoints = np.array([(word.start_ts + word.end_ts) / 2 for word in words])
    distance = np.maximum(
        np.maximum(starts[None, :] - midpoints[:, None], midpoints[:, None] - ends[None, :]), 0.0
    )
    return [labels[index] for index in distance.argmin(axis=1)]


def _unknown(
    labels: list[SpeakerLabel], words: list[Word], assigned: list[SpeakerLabel]
) -> list[bool]:
    """Returns for each word whether it belongs to an unknown run.

    A complete sentence that no label holds is unknown when it lasts `SHORT_SENTENCE_S` seconds or
    more; a shorter one takes, in `assigned`, the label of the next word a label holds, else of
    the previous one, and is unknown when no word of the transcript is held.
    """
    held = [
        any(label.start_ts <= (word.start_ts + word.end_ts) / 2 <= label.end_ts for label in labels)
        for word in words
    ]
    flags = [False] * len(words)
    short: list[tuple[int, int]] = []
    first = 0
    for index, word in enumerate(words):
        if word.text.rstrip().endswith(SENTENCE_MARKS):
            if not any(held[first : index + 1]):
                seconds = word.end_ts - words[first].start_ts
                if seconds < SHORT_SENTENCE_S:
                    short.append((first, index))
                else:
                    flags[first : index + 1] = [True] * (index + 1 - first)
            first = index + 1
    for first, last in short:
        after = [i for i in range(last + 1, len(words)) if held[i]]
        before = [i for i in range(first - 1, -1, -1) if held[i]]
        neighbour = after[0] if after else before[0] if before else None
        if neighbour is None:
            flags[first : last + 1] = [True] * (last + 1 - first)
            continue
        assigned[first : last + 1] = [assigned[neighbour]] * (last + 1 - first)
    return flags
