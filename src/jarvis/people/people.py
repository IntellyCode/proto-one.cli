from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import PeopleState, Person, SpeakerEmbedderPort, SpeakerLabel, TurnRecord
from jarvis.memory import MemoryStore
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.people.enrolment import Enrolment
from jarvis.people.owner_name import OwnerName
from jarvis.people.roster import Roster
from jarvis.people.segment_splitter import SegmentSplitter
from jarvis.people.speaker_corrector import SpeakerCorrector
from jarvis.people.speaker_labeller import SpeakerLabeller
from jarvis.people.track_assigner import TrackAssigner
from jarvis.people.voice_gallery import VoiceGallery


class People:
    """Who is speaking and who is present. Implements `PeoplePort`.

    `SpeakerLabeller` labels every complete sentence from the voice gallery, the conversation's
    tracks and the temporary guests of `Enrolment`, and the roster holds the labels; the
    sentence's audio is embedded by `SegmentSplitter`. With
    `embedder` absent, every segment labels as the owner with band `assumed`. `gallery` is the
    `VoiceGallery` that `correct_speaker` teaches at once and whose bands `IdentityPass` fits
    from the recorded corrections.
    """

    def __init__(
        self,
        store: MemoryStore,
        bus: EventBus,
        embedder: SpeakerEmbedderPort | None,
        owner: OwnerName,
        config: JarvisConfig,
    ) -> None:
        self.gallery = VoiceGallery(store.voices, store.kv, config.people)
        tracks = TrackAssigner()
        self._tracks = tracks
        self._roster = Roster()
        self._enrolment = Enrolment(
            store.persons,
            self.gallery,
            tracks,
            owner,
            config.people,
            store.lexicon,
            store.database,
        )
        self._corrector = SpeakerCorrector(
            SpeakerCorrectionStore(store.database),
            self._roster,
            self._enrolment,
            self.gallery,
            store.turns,
            bus,
        )
        splitter = None if embedder is None else SegmentSplitter(embedder, config.people)
        self._labeller = SpeakerLabeller(
            bus,
            splitter,
            store.persons,
            self.gallery,
            tracks,
            self._roster,
            self._enrolment,
            config.people,
        )

    @property
    def roster(self) -> list[Person]:
        """The people present in the current conversation, in order of first speech."""
        return self._roster.present

    async def settled(self, utterance_id: str) -> None:
        """Returns when every sentence of the utterance's final transcript is labelled."""
        await self._labeller.settled(utterance_id)

    async def load(self) -> None:
        """Loads the stored voice profiles and the fitted identity bands."""
        await self.gallery.load()

    async def run(self) -> None:
        """Labels speech segments until cancelled."""
        await self._labeller.run()

    def snapshot(self) -> PeopleState:
        """Returns the conversation's tracks, guests, people present, labels and latest label."""
        labels, vectors, last = self._roster.state()
        return PeopleState(
            tracks=self._tracks.snapshot(),
            current=self._tracks.current,
            guests=self._enrolment.guests,
            present=self.roster,
            labels=labels,
            vectors=vectors,
            last=last,
        )

    def restore(self, state: PeopleState) -> None:
        """Sets the conversation's tracks, guests, people present, labels and latest label."""
        self._tracks.restore(state.tracks, state.current)
        self._enrolment.restore(state.guests)
        self._roster.restore(state.present, state.labels, state.vectors, state.last)

    async def introduce(self, name: str, label: str | None = None) -> Person:
        """Gives the new name `name` to a new person, or to the unnamed voice labelled `label`.

        Returns:
            The named person.

        Raises:
            ValueError: `name` is already known, `label` already has a name, or no voice carries
                `label`; the message names the call that fits.
        """
        person = await self._enrolment.introduce(name, label)
        self._roster.update(person)
        return person

    async def forget_person(self, name: str) -> bool:
        """Deletes the person named `name` and their voice profile.

        Returns:
            Whether a person of that name existed.
        """
        return await self._enrolment.forget(name)

    async def forget_voice(self, name: str) -> bool:
        """Deletes the voice profile of the person named `name` and keeps the person.

        Returns:
            Whether a person of that name exists.
        """
        return await self._enrolment.forget_voice(name)

    async def correct_speaker(self, said_by: str | None, turns: list[TurnRecord]) -> int | None:
        """Moves the voiced `turns` and their clips to the stored person named `said_by`.

        With `said_by` None, the clips leave the people they were labelled as and the turns go
        to a new temporary guest of the conversation.

        Returns:
            The number of segments corrected, or None when nobody stored has that name.
        """
        return await self._corrector.correct(said_by, turns)

    def labels(self, utterance_id: str) -> list[SpeakerLabel]:
        """Returns the speaker labels of the utterance's segments, in segment order."""
        return self._roster.labels(utterance_id)
