from pathlib import Path

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Correction,
    FinalTranscript,
    Heard,
    HeardRun,
    PlaybackCut,
    PresenceRollup,
    SpokenResult,
    TurnRecorded,
)
from jarvis.lexicon import lexicon_curator
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.turn_recorder import TurnRecorder
from tests.turns.fakes import (
    FakeConversationStore,
    FakeTurnLog,
    RecordingBus,
    VirtualClock,
    tokens,
    words,
)

TURNS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns
REPLY_FIELDS = {"bridge_source": "none", "bridge_text": None, "task_id": None}


def recorder(
    channel="voice", off_record=lambda: False
) -> tuple[TurnRecorder, FakeTurnLog, RecordingBus, VirtualClock]:
    time, bus, log = VirtualClock(), RecordingBus(), FakeTurnLog()
    clock = ConversationClock(TURNS, bus, FakeConversationStore(), log, time.now, time.sleep)
    return TurnRecorder(log, bus, clock, channel, time.now, off_record=off_record), log, bus, time


def one(final: FinalTranscript) -> Heard:
    """Returns `final` heard as one run of the owner."""
    run = HeardRun(
        person_id="owner",
        display="Denis",
        band="assumed",
        text=final.text,
        start_ts=final.t_start,
        end_ts=final.t_end,
    )
    return Heard(runs=[run])


def spoken(text: str, first_audio_ts: float | None, finished_ts: float, cut=None) -> SpokenResult:
    return SpokenResult(
        utterance_id="U-1",
        text_spoken=text,
        first_audio_ts=first_audio_ts,
        finished_ts=finished_ts,
        was_stopped=cut is not None,
        cut=cut,
    )


async def test_voice_user_turn_carries_the_transcript_and_the_rollup_affect():
    turns, log, bus, time = recorder()
    turns.rollup = PresenceRollup(
        ts=0.0,
        window_start=0.0,
        present_fraction=1.0,
        dominant_activity=None,
        mean_valence=0.4,
        mean_arousal=0.2,
        n_frames_with_face=3,
    )
    end = time.now()
    final = FinalTranscript(
        ts=end,
        utterance_id="U-1",
        text="hello there",
        raw_text="hello there",
        words=words("hello there", end),
        tokens=tokens("hello there", end),
        corrections=[],
        t_start=end - 1,
        t_end=end,
        mean_confidence=0.9,
    )
    (record,) = await turns.voice_user("T-1", "confident", final, one(final))
    assert (record.turn_id, record.channel, record.text) == ("T-1", "voice", "hello there")
    assert (record.end_of_turn_mode, record.stt_mean_confidence) == ("confident", 0.9)
    assert (record.user_valence, record.user_arousal) == (0.4, 0.2)
    assert (record.person_id, record.t_start, record.t_end) == ("owner", end - 1, end)
    assert log.records == [record]
    assert [e.record for e in bus.of(TurnRecorded)] == [record]


async def test_a_recorded_turn_is_logged_with_its_person_and_addressee():
    turns, _, _, time = recorder()
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    end = time.now()
    final = FinalTranscript(
        ts=end,
        utterance_id="U-1",
        text="hello there",
        raw_text="hello there",
        words=words("hello there", end),
        tokens=tokens("hello there", end),
        corrections=[],
        t_start=end - 1,
        t_end=end,
        mean_confidence=0.9,
    )
    await turns.voice_user("T-1", "confident", final, one(final))
    logger.remove(sink)
    assert lines == ["Turn recorded: T-1 user person_id=owner addressee_id=None"]


async def test_each_run_is_one_user_turn_with_its_person_words_and_corrections():
    turns, log, _, time = recorder()
    end = time.now()
    correction = Correction(
        raw_span="night",
        term="Knightian",
        term_id="L-1",
        alias_id=None,
        method="fuzzy",
        cost=0.2,
        start_ts=end - 0.4,
        end_ts=end - 0.2,
    )
    final = FinalTranscript(
        ts=end,
        utterance_id="U-2",
        text="so what Knightian uncertainty",
        raw_text="so what night uncertainty",
        words=words("so what night uncertainty", end),
        tokens=tokens("so what night uncertainty", end),
        corrections=[correction],
        t_start=end - 1,
        t_end=end,
        mean_confidence=0.8,
    )
    heard = Heard(
        runs=[
            HeardRun(
                person_id="owner",
                display="Denis",
                band="known",
                text="so what",
                start_ts=end - 0.8,
                end_ts=end - 0.4,
            ),
            HeardRun(
                person_id=None,
                display="Guest 1",
                band="unknown",
                text="Knightian uncertainty",
                start_ts=end - 0.4,
                end_ts=end,
            ),
        ]
    )
    first, second = await turns.voice_user("T-9", "confident", final, heard)
    assert log.records == [first, second]
    assert (first.person_id, first.text, first.raw_text, first.corrections) == (
        "owner",
        "so what",
        "so what",
        [],
    )
    assert (second.turn_id, second.person_id, second.raw_text) == (
        "T-9",
        None,
        "night uncertainty",
    )
    assert (second.corrections, second.utterance_id) == ([correction], "U-2")
    assert first.turn_id != "T-9"


async def test_a_typed_turn_belongs_to_the_owner():
    turns, _, _, time = recorder("text")
    record = await turns.text_user("hello", time.now())
    assert record.person_id == "owner"


async def test_a_heard_run_is_one_voice_user_turn_with_its_id_person_text_and_span():
    turns, log, bus, time = recorder()
    end = time.now()
    run = HeardRun(
        person_id="owner",
        display="Maya",
        band="assumed",
        text="mhm",
        start_ts=end - 0.3,
        end_ts=end,
    )
    record = await turns.heard_user("T-4", run)
    assert (record.turn_id, record.speaker, record.channel) == ("T-4", "user", "voice")
    assert (record.text, record.person_id) == ("mhm", "owner")
    assert (record.t_start, record.t_end, record.end_of_turn_mode) == (end - 0.3, end, None)
    assert log.records == [record]
    assert [e.record for e in bus.of(TurnRecorded)] == [record]


async def test_a_voice_turn_keeps_what_was_heard_for_the_lexicon_curator():
    turns, log, _, time = recorder()
    end = time.now()
    correction = Correction(
        raw_span="night",
        term="Knightian",
        term_id="L-1",
        alias_id=None,
        method="fuzzy",
        cost=0.2,
        start_ts=end - 1,
        end_ts=end - 0.6,
    )
    final = FinalTranscript(
        ts=end,
        utterance_id="U-7",
        text="Knightian uncertainty",
        raw_text="night uncertainty",
        words=words("night uncertainty", end),
        tokens=tokens("night uncertainty", end),
        corrections=[correction],
        t_start=end - 1,
        t_end=end,
        mean_confidence=0.6,
    )
    (record,) = await turns.voice_user("T-1", "confident", final, one(final))
    (stored,) = log.records
    assert (stored.text, stored.raw_text) == ("Knightian uncertainty", "night uncertainty")
    assert (stored.corrections, stored.utterance_id) == ([correction], "U-7")
    assert lexicon_curator._raw(record) == "night uncertainty"


async def test_reply_joins_the_results_and_measures_latency_from_the_last_word():
    turns, log, _, time = recorder()
    now = time.now()
    results = [spoken("Right.", now + 0.6, now + 1.0), spoken("The plan.", now + 1.0, now + 2.0)]
    await turns.reply(results, now, now - 0.03, None, **REPLY_FIELDS)
    (record,) = log.records
    assert (record.speaker, record.text, record.t_start, record.t_end) == (
        "assistant",
        "Right. The plan.",
        now + 0.6,
        now + 2.0,
    )
    assert record.latency_to_first_audio_ms == pytest.approx(630)
    assert (record.was_interrupted, record.end_of_turn_mode) == (False, None)


async def test_stopped_reply_is_a_barge_in_with_the_fraction_played():
    turns, log, _, time = recorder("text")
    now = time.now()
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="One two",
        fraction_played=0.5,
        spoken_prefix="One",
    )
    await turns.reply([spoken("One", now, now + 0.1, cut)], now, None, None, **REPLY_FIELDS)
    (record,) = log.records
    assert (record.channel, record.was_interrupted, record.end_of_turn_mode) == (
        "text",
        True,
        "barge_in",
    )
    assert (record.interrupted_at_fraction, record.latency_to_first_audio_ms) == (0.5, None)


async def test_reply_with_no_words_heard_writes_nothing():
    turns, log, _, time = recorder()
    await turns.reply([spoken("", None, time.now())], time.now(), None, "proactive")
    assert log.records == []


async def test_recent_keeps_the_last_two_turns():
    turns, _, _, time = recorder("text")
    written = [await turns.text_user(text, time.now()) for text in ["one", "two", "three"]]
    assert turns.recent == written[1:]
    assert {t.end_of_turn_mode for t in written} == {"text"}


async def test_turns_written_off_the_record_carry_the_flag():
    turns, log, _, time = recorder(off_record=lambda: True)
    end = time.now()
    final = FinalTranscript(
        ts=end,
        utterance_id="U-1",
        text="hello there",
        raw_text="hello there",
        words=words("hello there", end),
        tokens=tokens("hello there", end),
        corrections=[],
        t_start=end - 1,
        t_end=end,
        mean_confidence=0.9,
    )
    await turns.voice_user("T-1", "confident", final, one(final))
    await turns.text_user("hello", time.now())
    await turns.reply([spoken("Right.", end, end + 1.0)], end, None, None, **REPLY_FIELDS)
    assert [record.off_record for record in log.records] == [True, True, True]


async def test_an_own_cut_keeps_where_it_fell_and_reads_uninterrupted():
    turns, log, _, time = recorder("text")
    now = time.now()
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="One two",
        fraction_played=0.5,
        spoken_prefix="One",
    )
    result = SpokenResult(
        utterance_id="U-1",
        text_spoken="One",
        first_audio_ts=now,
        finished_ts=now + 0.1,
        was_stopped=False,
        cut=cut,
    )
    await turns.reply([result], now, None, None, **REPLY_FIELDS)
    (record,) = log.records
    assert record.was_interrupted is False
    assert record.interrupted_clause_text == "One two"
    assert record.end_of_turn_mode is None
    assert record.text == "One…"


async def test_a_steered_reply_marks_the_cut_inside_its_text():
    turns, log, _, time = recorder("text")
    now = time.now()
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="The paper is from 2019.",
        fraction_played=0.6,
        spoken_prefix="The paper is from",
    )
    first = SpokenResult(
        utterance_id="U-1",
        text_spoken="The paper is from",
        first_audio_ts=now,
        finished_ts=now + 0.5,
        was_stopped=False,
        cut=cut,
    )
    second = spoken("Actually, it is from 2019.", now + 0.6, now + 1.5)
    await turns.reply([first, second], now, None, None, **REPLY_FIELDS)
    (record,) = log.records
    assert record.text == "The paper is from… Actually, it is from 2019."


async def test_an_uncut_reply_carries_no_mark():
    turns, log, _, time = recorder("text")
    now = time.now()
    await turns.reply(
        [spoken("The paper is from 2019.", now, now + 1.0)], now, None, None, **REPLY_FIELDS
    )
    (record,) = log.records
    assert "…" not in record.text
