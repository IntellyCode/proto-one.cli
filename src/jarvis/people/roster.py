import numpy as np

from jarvis.contracts import Person, SpeakerLabel
from jarvis.people.display import display


class Roster:
    """The people present in the current conversation and the speaker of each segment.

    `present` lists each person once, in order of first speech. `labels` returns an utterance's
    segment labels in segment order, and `vector` a segment's unit speaker embedding. `last` is
    the latest label, `relabel` sets the speaker of corrected segments, and `change` the displays
    of the previous and the latest speaker when the latest segment changed speaker.
    """

    def __init__(self) -> None:
        self._present: dict[str, Person] = {}
        self._labels: dict[str, list[SpeakerLabel]] = {}
        self._vectors: dict[str, np.ndarray] = {}
        self.last: SpeakerLabel | None = None
        self.change: tuple[str, str] | None = None

    @property
    def present(self) -> list[Person]:
        """The people present, in order of first speech."""
        return list(self._present.values())

    def person(self, person_id: str) -> Person | None:
        """Returns the present person with `person_id`, or None when absent."""
        return self._present.get(person_id)

    def labels(self, utterance_id: str) -> list[SpeakerLabel]:
        """Returns the labels of the utterance's segments, in segment order."""
        return list(self._labels.get(utterance_id, []))

    def vector(self, segment_id: str) -> np.ndarray | None:
        """Returns the unit speaker embedding of the segment, None for a segment without one."""
        return self._vectors.get(segment_id)

    def record(
        self, utterance_id: str, label: SpeakerLabel, person: Person, vector: np.ndarray | None
    ) -> None:
        """Records `label`, spoken by `person`, as the latest segment of `utterance_id`.

        `vector` is the segment's unit speaker embedding, None without an embedder. A label whose
        segment id the utterance already holds replaces that label in place, and `last` and
        `change` stay as they are.
        """
        self._present.setdefault(person.person_id, person)
        if vector is not None:
            self._vectors[label.segment_id] = vector
        held = self._labels.setdefault(utterance_id, [])
        for index, old in enumerate(held):
            if old.segment_id == label.segment_id:
                held[index] = label
                return
        held.append(label)
        previous = self.last
        self.last = label
        if previous is not None and previous.display != label.display:
            self.change = (previous.display, label.display)
        else:
            self.change = None

    def relabel(self, segment_ids: set[str], person: Person, person_id: str | None) -> None:
        """Labels the segments `segment_ids` as spoken by `person` and marks them present.

        `person_id` is the labels' person id: the person's own, or None for a temporary guest.
        """
        self._present.setdefault(person.person_id, person)
        self._labels = {
            utterance_id: [
                label.model_copy(update={"person_id": person_id, "display": display(person)})
                if label.segment_id in segment_ids
                else label
                for label in items
            ]
            for utterance_id, items in self._labels.items()
        }

    def update(self, person: Person) -> None:
        """Replaces the present person with the id of `person` by `person`."""
        if person.person_id in self._present:
            self._present[person.person_id] = person

    def state(
        self,
    ) -> tuple[dict[str, list[SpeakerLabel]], dict[str, list[float]], SpeakerLabel | None]:
        """Returns the utterance labels, the segment vectors and the latest label."""
        return (
            {utterance_id: list(items) for utterance_id, items in self._labels.items()},
            {segment_id: vector.tolist() for segment_id, vector in self._vectors.items()},
            self.last,
        )

    def restore(
        self,
        people: list[Person],
        labels: dict[str, list[SpeakerLabel]],
        vectors: dict[str, list[float]],
        last: SpeakerLabel | None,
    ) -> None:
        """Sets the people present, the utterance labels, the vectors and the latest label."""
        self._present = {person.person_id: person for person in people}
        self._labels = {utterance_id: list(items) for utterance_id, items in labels.items()}
        self._vectors = {
            segment_id: np.asarray(vector, dtype=np.float32)
            for segment_id, vector in vectors.items()
        }
        self.last = last

    def clear(self) -> None:
        """Forgets the conversation."""
        self._present = {}
        self._labels = {}
        self._vectors = {}
        self.last = None
        self.change = None
