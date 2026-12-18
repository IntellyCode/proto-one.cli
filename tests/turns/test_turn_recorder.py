from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Correction,
    FinalTranscript,
    Heard,
    HeardRun,
    PlaybackCut,
    SpokenResult,
    TurnRecorded,
)
from jarvis.speech.clause_state import ClauseState
from jarvis.speech.joined_text import joined_text
from jarvis.speech.utterance_cut import utterance_cut
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.turn_recorder import CUT_MARK, TurnRecorder
from jarvis.ui.transcript_printer import TranscriptPrinter
from tests.turns.fakes import (
    FakeConversationStore,
    FakeTurnLog,
    RecordingBus,
    VirtualClock,
    tokens,
    words,
)

DONE = ClauseState(1.0, True, True)
PRINTER = TranscriptPrinter()
TURNS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns
REPLY_FIELDS = {"source": "system1", "bridge_source": "none", "bridge_text": None, "task_id": None}


def recorder(
    channel="voice",
) -> tuple[TurnRecorder, FakeTurnLog, RecordingBus, VirtualClock]:
    time, bus, log = VirtualClock(), RecordingBus(), FakeTurnLog()
    clock = ConversationClock(bus, FakeConversationStore(), log, time.now)
    return TurnRecorder(log, bus, clock, channel, time.now), log, bus, time


def one(final: FinalTranscript) -> Heard:
    """Returns `final` heard as one run of the owner."""
    run = HeardRun(
        person_id="owner",
        display="Alex",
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


async def test_voice_user_turn_carries_the_transcript():
    turns, log, bus, time = recorder()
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
    assert (record.user_valence, record.user_arousal) == (None, None)
    assert (record.person_id, record.t_start, record.t_end) == ("owner", end - 1, end)
    assert log.records == [record]
    assert [e.record for e in bus.of(TurnRecorded)] == [record]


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
                display="Alex",
                band="assumed",
                text="so what",
                start_ts=end - 0.8,
                end_ts=end - 0.4,
            ),
            HeardRun(
                person_id="owner",
                display="Alex",
                band="assumed",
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
        "owner",
        "night uncertainty",
    )
    assert (second.corrections, second.utterance_id) == ([correction], "U-2")
    assert first.turn_id != "T-9"


async def test_a_typed_turn_belongs_to_the_owner():
    turns, _, _, time = recorder("text")
    record = await turns.text_user("hello", time.now())
    assert (record.person_id, record.source) == ("owner", "owner")


async def test_reply_writes_the_source_it_is_given():
    turns, log, _, time = recorder("voice")
    now = time.now()
    record = await turns.reply(
        [spoken("Right.", now, now + 1.0)],
        now,
        None,
        None,
        **{**REPLY_FIELDS, "source": "interjection"},
    )
    assert record.source == "interjection"
    assert log.records == [record]


async def test_a_voice_turn_keeps_the_raw_transcript_beside_the_corrected_text():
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
    await turns.voice_user("T-1", "confident", final, one(final))
    (stored,) = log.records
    assert (stored.text, stored.raw_text) == ("Knightian uncertainty", "night uncertainty")
    assert (stored.corrections, stored.utterance_id) == ([correction], "U-7")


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


async def test_every_turn_is_written_on_the_record():
    turns, log, _, time = recorder()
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
    assert [record.off_record for record in log.records] == [False, False, False]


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


async def test_a_reply_of_two_results_marks_the_cut_inside_its_text():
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


LABELS = ["one two.\n\n", "three four.\n\n", "five six seven eight."]
LIVE = [(label, float(index), 1.0) for index, label in enumerate(LABELS)]


async def test_an_interrupted_reply_records_the_paragraphs_of_its_live_entry():
    turns, log, _, time = recorder("voice")
    now = time.now()
    states = [DONE, DONE, ClauseState(0.5, True, False)]
    cut = utterance_cut("U-1", LABELS, states, False, 15.5, [None] * 3)
    assert cut is not None
    await turns.reply(
        [spoken(cut.spoken_prefix, now, now + 3.0, cut)], now, None, None, **REPLY_FIELDS
    )
    (record,) = log.records
    assert record.text == "one two.\n\nthree four.\n\nfive six" + CUT_MARK
    assert record.text.startswith(PRINTER.revealed(LIVE, 2.5, 15.5))
    assert PRINTER.revealed(LIVE, 2.5, 15.5) == "one two.\n\nthree four.\n\nfive six"


async def test_the_live_entry_is_a_prefix_of_the_recorded_text_whole_or_interrupted():
    for stopped_at in (None, 2.5):
        turns, log, _, time = recorder("voice")
        now = time.now()
        if stopped_at is None:
            result = spoken(joined_text(LABELS), now, now + 3.0)
        else:
            states = [DONE, DONE, ClauseState(0.5, True, False)]
            cut = utterance_cut("U-1", LABELS, states, False, 15.5, [None] * 3)
            result = spoken(cut.spoken_prefix, now, now + 3.0, cut)
        await turns.reply([result], now, None, None, **REPLY_FIELDS)
        text = log.records[-1].text.removesuffix(CUT_MARK)
        for at in (0.3, 0.8, 1.0, 1.5, 2.0, 2.5, stopped_at or 3.0):
            started = [clause for clause in LIVE if clause[1] <= at]
            assert text.startswith(PRINTER.revealed(started, at, 15.5))


async def test_an_opener_heard_whole_is_the_opener_text_and_the_text_is_unchanged():
    turns, log, _, time = recorder("voice")
    now = time.now()
    record = await turns.reply(
        [spoken("Right then. The urn wins.", now, now + 2.0)],
        now,
        None,
        None,
        opener="Right then.",
        **REPLY_FIELDS,
    )
    assert record.opener_text == "Right then."
    assert record.text == "Right then. The urn wins."


async def test_an_opener_cut_inside_it_keeps_the_heard_part():
    turns, log, _, time = recorder("voice")
    now = time.now()
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="Right then.",
        fraction_played=0.4,
        spoken_prefix="Right the",
    )
    record = await turns.reply(
        [spoken("Right the", now, now + 1.0, cut=cut)],
        now,
        None,
        None,
        opener="Right then.",
        **REPLY_FIELDS,
    )
    assert record.opener_text == "Right the"
    assert record.text == "Right the" + CUT_MARK


async def test_a_reply_without_an_opener_has_no_opener_text():
    turns, log, _, time = recorder("voice")
    now = time.now()
    record = await turns.reply(
        [spoken("The urn wins.", now, now + 1.0)], now, None, None, **REPLY_FIELDS
    )
    assert record.opener_text is None


async def test_a_reply_that_is_only_the_opener_has_the_opener_as_its_text():
    turns, log, _, time = recorder("voice")
    now = time.now()
    record = await turns.reply(
        [spoken("Right then.", now, now + 1.0)],
        now,
        None,
        None,
        opener="Right then.",
        **REPLY_FIELDS,
    )
    assert record.opener_text == record.text == "Right then."


async def test_an_opener_absent_from_the_start_of_the_reply_is_none():
    turns, log, _, time = recorder("voice")
    now = time.now()
    record = await turns.reply(
        [spoken("The urn wins.", now, now + 1.0)],
        now,
        None,
        None,
        opener="Right then.",
        **REPLY_FIELDS,
    )
    assert record.opener_text is None
    assert record.text == "The urn wins."
