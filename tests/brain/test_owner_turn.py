from jarvis.brain.owner_turn import OwnerTurn
from jarvis.contracts import Heard, HeardRun
from jarvis.memory.person_store import OWNER
from tests.memory.samples import turn
from tests.turns.fakes import label
from tests.turns.test_speaker_runs import runs, sentences


class StubTurns:
    """`TurnLog` stand-in holding fixed turns by id."""

    def __init__(self, *records):
        self._records = {record.turn_id: record for record in records}

    async def get(self, turn_id: str):
        """Returns the turn with `turn_id`, or None."""
        return self._records.get(turn_id)

    async def since(self, ts: float, channel: str):
        """Returns the user turns of `channel` that start after `ts`."""
        return [
            record
            for record in self._records.values()
            if record.speaker == "user" and record.channel == channel and record.t_start > ts
        ]

    async def recent(self, n: int, before_ts: float | None = None):
        """Returns the last `n` turns that start before `before_ts`, oldest first."""
        turns = sorted(self._records.values(), key=lambda record: record.t_start)
        return [one for one in turns if before_ts is None or one.t_start < before_ts][-n:]

    async def last_user_turn(self):
        """Returns the user turn with the latest `t_start`, or None."""
        user = [record for record in self._records.values() if record.speaker == "user"]
        return max(user, key=lambda record: record.t_start) if user else None


class StubSpeakers:
    """`SpeakerRuns` stand-in returning one fixed `Heard` for every utterance."""

    short_run_s = 1.5

    def __init__(self, heard: Heard | None):
        self._heard = heard

    async def written(self):
        """Returns at once; every turn is written."""

    def covered(self, turn_id: str):
        """Returns no covered runs."""
        return None

    def of(self, utterance_id: str | None):
        """Returns the fixed `Heard`."""
        return self._heard


def run(person_id: str, band: str) -> HeardRun:
    return HeardRun(
        person_id=person_id, display="Alex", band=band, text="Hello.", start_ts=1.0, end_ts=2.0
    )


def spoken(
    display: str,
    person_id: str | None,
    band: str,
    text: str,
    speech_s: float,
    start_ts: float = 0.0,
):
    return HeardRun(
        person_id=person_id,
        display=display,
        band=band,
        text=text,
        start_ts=start_ts,
        end_ts=start_ts + 2.0,
        speech_s=speech_s,
    )


async def owner_check(*runs: HeardRun) -> OwnerTurn:
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", utterance_id="U-1")
    return OwnerTurn(StubTurns(record), StubSpeakers(Heard(runs=list(runs))))


async def test_the_owners_request_after_a_stray_guest_label_is_the_owners():
    check = await owner_check(
        spoken("Guest 3", "PN-3", "unknown", "Hey Jarvis, so", 0.34),
        spoken(
            "Alex", OWNER, "known", "uh figure out why the display thing failed, and two tasks",
            3.69,
        ),
    )
    assert await check.refusal("T-1") is None


async def test_the_owners_tentative_voice_fails_the_gate():
    check = await owner_check(
        spoken("Alex", OWNER, "tentative", "open the panel and show me the plot", 2.6)
    )
    assert await check.refusal("T-1") == (
        'Alex (band tentative, 2.60 s) said "open the panel and show me the plot" in turn T-1'
    )


async def test_a_guests_request_is_the_guests():
    check = await owner_check(
        spoken("Guest 3", "PN-3", "unknown", "Jarvis, open my mail and read it out", 2.4)
    )
    assert await check.refusal("T-1") == (
        'Guest 3 (band unknown, 2.40 s) said "Jarvis, open my mail and read it out" in turn T-1'
    )


async def test_a_guest_speaking_the_request_after_the_owners_call_is_the_guests():
    check = await owner_check(
        spoken("Alex", OWNER, "known", "Jarvis", 0.5),
        spoken("Guest 3", "PN-3", "unknown", "send an email to everyone in my contacts", 2.8),
    )
    assert await check.holds("T-1") is False


async def test_short_runs_alone_are_judged_together():
    check = await owner_check(
        spoken("Alex", OWNER, "known", "Jarvis", 0.5),
        spoken("Guest 3", "PN-3", "unknown", "open Safari", 0.9),
    )
    assert await check.holds("T-1") is False


async def test_a_typed_turn_is_the_owners():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).holds("T-1") is True


async def test_a_known_owner_voice_is_the_owners():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", utterance_id="U-1")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "known")]))
    assert await OwnerTurn(StubTurns(record), speakers).holds("T-1") is True


async def test_an_assumed_owner_voice_is_not():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", utterance_id="U-1")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "assumed")]))
    assert await OwnerTurn(StubTurns(record), speakers).holds("T-1") is False


async def test_a_turn_with_a_guest_run_is_not():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", utterance_id="U-1")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "known"), run("guest-1", "known")]))
    assert await OwnerTurn(StubTurns(record), speakers).holds("T-1") is False


async def test_the_owners_typed_turn_in_the_open_conversation_is_present():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).present("C-1", 600.0, 100.0) is True


async def test_a_guest_voice_last_is_absent():
    typed = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    guest = turn("T-2", "C-1", 2.0, "Hello.", speaker="user", utterance_id="U-2")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "known"), run("guest-1", "known")]))
    assert await OwnerTurn(StubTurns(typed, guest), speakers).present("C-1", 600.0, 100.0) is False


async def test_a_closed_conversation_is_absent():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).present(None, 600.0, 100.0) is False


async def test_a_turn_older_than_the_limit_is_absent():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).present("C-1", 600.0, 1000.0) is False


async def test_a_read_back_nobody_answered_has_no_confirming_turn():
    owner = OwnerTurn(StubTurns(), StubSpeakers(None))

    answer = await owner.confirmation(100.0, "general", 600.0)

    assert answer.turn_id is None
    assert answer.refusal is not None


READ_BACK = (("Read", 0.0, 1.0), ("it", 1.0, 2.0), ("back.", 2.0, 3.0))


def test_an_unplaced_sentence_beside_the_owners_refuses_the_turn():
    speakers, _ = runs(label("Alex", 0.0, 3.0))
    heard = speakers.heard(sentences(*READ_BACK, ("Delete", 3.5, 4.2), ("it.", 4.2, 4.8)))
    assert OwnerTurn(None, speakers).run_refusal(heard, "T-1") is not None


def test_a_sentence_under_a_second_beside_the_owners_joins_the_owners_turn():
    speakers, _ = runs(label("Alex", 0.0, 3.0))
    heard = speakers.heard(sentences(*READ_BACK, ("Thanks.", 3.5, 3.9)))
    assert OwnerTurn(None, speakers).run_refusal(heard, "T-1") is None


def test_the_owners_sentence_with_his_own_unfinished_tail_passes():
    speakers, _ = runs(label("Alex", 0.0, 3.0))
    heard = speakers.heard(sentences(*READ_BACK, ("Uh", 3.5, 3.8), ("let's", 3.8, 4.1)))
    assert OwnerTurn(None, speakers).run_refusal(heard, "T-1") is None


class UtteranceSpeakers(StubSpeakers):
    """`SpeakerRuns` stand-in returning the `Heard` of each utterance id."""

    def __init__(self, heard: dict[str, Heard]):
        self._by_utterance = heard

    def covered(self, turn_id: str):
        """Returns no covered runs."""
        return None

    def of(self, utterance_id: str | None):
        """Returns the `Heard` of `utterance_id`."""
        return self._by_utterance.get(utterance_id)


async def test_the_owners_short_yes_after_a_read_back_confirms_in_general_mode():
    request = turn("T-1", "C-1", 1.0, "Send it to Anna.", speaker="user", utterance_id="U-1")
    yes = turn("T-3", "C-1", 12.0, "Yes.", speaker="user", utterance_id="U-3")
    speakers = UtteranceSpeakers(
        {
            "U-1": Heard(runs=[spoken("Alex", OWNER, "known", "Send it to Anna.", 2.0, 1.0)]),
            "U-3": Heard(runs=[spoken("Alex", OWNER, "tentative", "Yes.", 0.4, 12.0)]),
        }
    )
    answer = await OwnerTurn(StubTurns(request, yes), speakers).confirmation(
        10.0, "general", 600.0
    )
    assert (answer.turn_id, answer.refusal) == ("T-3", None)


def test_short_sentences_from_an_unplaced_voice_alone_refuse_the_turn():
    speakers, _ = runs(label("Alex", 5.0, 6.0))
    heard = speakers.heard(sentences(("Yes.", 0.0, 0.3), ("Do", 0.5, 0.7), ("it.", 0.7, 0.9)))
    assert OwnerTurn(None, speakers).run_refusal(heard, "T-1") is not None



async def test_a_turn_is_judged_on_the_runs_that_overlap_its_span():
    heard = Heard(
        runs=[
            spoken("Alex", OWNER, "known", "start the report", 2.0, start_ts=0.0),
            spoken("Guest 1", "PN-1", "unknown", "did you see the game.", 2.0, start_ts=3.0),
        ]
    )
    record = turn("T-1", "C-1", 0.0, "start the report", speaker="user", utterance_id="U-1")
    later = turn("T-2", "C-1", 3.0, "did you see the game.", speaker="user", utterance_id="U-1")
    check = OwnerTurn(StubTurns(record, later), StubSpeakers(heard))
    assert await check.refusal("T-1") is None
    assert "Guest 1" in await check.refusal("T-2")
