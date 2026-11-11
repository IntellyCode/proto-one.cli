import numpy as np

from jarvis.contracts import Person, SpeakerLabel


class Roster:
    """The people present in the current conversation and the speaker of each segment.

    `present` lists each person once, in order of first speech. `labels` returns an utterance's
    segment labels in segment order, and `vector` a segment's unit speaker embedding. `last` is
    the latest label, and `change` the displays of the previous and the latest speaker when the
    latest segment changed speaker.
    """

    def __init__(self):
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
    ):
        """Records `label`, spoken by `person`, as the latest segment of `utterance_id`.

        `vector` is the segment's unit speaker embedding, None without an embedder.
        """
        self._present.setdefault(person.person_id, person)
        self._labels.setdefault(utterance_id, []).append(label)
        if vector is not None:
            self._vectors[label.segment_id] = vector
        previous = self.last
        self.last = label
        if previous is not None and previous.display != label.display:
            self.change = (previous.display, label.display)
        else:
            self.change = None

    def update(self, person: Person):
        """Replaces the present person with the id of `person` by `person`."""
        if person.person_id in self._present:
            self._present[person.person_id] = person

    def restore(self, people: list[Person]):
        """Sets the people present to `people`, in order of first speech."""
        self._present = {person.person_id: person for person in people}

    def clear(self):
        """Forgets the conversation."""
        self._present = {}
        self._labels = {}
        self._vectors = {}
        self.last = None
        self.change = None
