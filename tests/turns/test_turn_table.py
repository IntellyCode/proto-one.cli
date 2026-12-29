"""The table of the turn in `docs/ai/turns.md`: each state of the floor against each event."""

import pytest

from jarvis.contracts import (
    FinalTranscript,
    QueueNoted,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    UserTextSubmitted,
    VoiceBargeIn,
)
from tests.turns.fakes import notice, settle
from tests.turns.test_turn_controller import Rig

LONG = " ".join(["word"] * 40) + "."


async def idle(rig: Rig):
    pass


async def speaking(rig: Rig):
    rig.start_speech()
    await rig.time.advance(0.3)


async def paused(rig: Rig):
    rig.responder.start_outcome = None
    await rig.speak()
    await rig.time.advance(0.5)


async def thinking(rig: Rig):
    rig.responder.start_outcome = "nothing"
    await rig.speak()
    await rig.time.advance(1.0)


async def answering(rig: Rig):
    rig.responder.delay_s = 3.0
    await rig.commit()


async def playing(rig: Rig):
    rig.responder.reply = LONG
    await rig.commit()
    await rig.time.advance(0.5)


async def gap(rig: Rig):
    await playing(rig)
    rig.speech_out.gap = True


async def news_silent(rig: Rig):
    rig.responder.delay_s = 3.0
    rig.publish(notice("status", rig.time.now()))
    await rig.time.advance(0.5)


async def news_sounding(rig: Rig):
    rig.responder.inject_reply = LONG
    rig.publish(notice("status", rig.time.now()))
    await rig.time.advance(0.5)


STATES = {
    "idle": idle,
    "he speaks": speaking,
    "a draft waits": paused,
    "a draft of nothing": thinking,
    "a reply without sound": answering,
    "a reply plays": playing,
    "a gap in a reply": gap,
    "news without sound": news_silent,
    "news plays": news_sounding,
}


def final(rig: Rig, text: str) -> FinalTranscript:
    now = rig.time.now()
    return FinalTranscript(
        ts=now,
        utterance_id="U-2",
        text=text,
        raw_text=text,
        words=[],
        tokens=[],
        corrections=[],
        t_start=now - 0.3,
        t_end=now,
        mean_confidence=None,
    )


async def speech_start(rig: Rig):
    rig.start_speech()


async def first_word(rig: Rig):
    rig.start_speech()
    await rig.time.advance(0.1)
    rig.partial("no", rig.time.now())


async def wordless_sound(rig: Rig):
    if rig.controller.state != "user_speaking":
        rig.speech_in.final = final(rig, "")
    rig.start_speech()
    await rig.time.advance(0.2)
    now = rig.time.now()
    rig.publish(SpeechStopped(ts=now, utterance_id="U-2", offset_ts=now))
    await rig.time.advance(0.7)


async def voice_over(rig: Rig):
    now = rig.time.now()
    rig.publish(VoiceBargeIn(ts=now, utterance_id="U-2", onset_ts=now))
    rig.publish(SpeechStarted(ts=now, utterance_id="U-2", onset_ts=now))


async def typed_line(rig: Rig):
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="and the weather"))


async def typed_to_jarvis(rig: Rig):
    rig.publish(UserTextSubmitted(ts=rig.time.now(), text="Jarvis, stop."))


async def stop_key(rig: Rig):
    rig.publish(StopRequested(ts=rig.time.now(), source="key"))


async def time_passes(rig: Rig):
    rig.speech_out.gap = False
    await rig.time.advance(8.0)


async def news_tick(rig: Rig):
    rig.publish(notice("status", rig.time.now(), "R-2"))
    await rig.time.advance(0.1)


EVENTS = {
    "speech start": speech_start,
    "first word": first_word,
    "a wordless sound": wordless_sound,
    "voice over playback": voice_over,
    "typed line": typed_line,
    "typed to Jarvis": typed_to_jarvis,
    "stop key": stop_key,
    "time passes": time_passes,
    "news at a tick": news_tick,
}


def counts(rig: Rig) -> dict[str, int]:
    """What the controller has asked of its ports so far."""
    responder = rig.responder
    return {
        "draft": len(responder.anticipated),
        "expect_more": responder.expected,
        "drop_draft": responder.drafts_dropped,
        "stop": responder.stops,
        "silence": rig.speech_out.stops,
        "answer": len(responder.calls),
        "news": len(responder.injected),
        "ended": responder.ends,
        "abandon": rig.speech_in.abandons,
        "cut": sum(1 for e in rig.of(QueueNoted) if e.kind == "cut"),
        "hold": sum(1 for e in rig.of(QueueNoted) if e.kind == "held_speech"),
    }


TABLE = {
    "idle": (
        "idle",
        {
            "speech start": ("user_speaking", ""),
            "first word": ("user_speaking", ""),
            "a wordless sound": ("user_paused", ""),
            "voice over playback": ("user_speaking", ""),
            "typed line": ("answer_speaking", "answer"),
            "typed to Jarvis": ("answer_speaking", "answer"),
            "stop key": ("idle", "stop"),
            "time passes": ("idle", ""),
            "news at a tick": ("interjecting", "news"),
        },
    ),
    "he speaks": (
        "user_speaking",
        {
            "speech start": ("user_speaking", ""),
            "first word": ("user_speaking", ""),
            "a wordless sound": ("user_paused", ""),
            "voice over playback": ("user_speaking", ""),
            "typed line": ("answer_speaking", "answer"),
            "typed to Jarvis": ("answer_speaking", "answer"),
            "stop key": ("user_speaking", "stop"),
            "time passes": ("user_speaking", ""),
            "news at a tick": ("user_speaking", ""),
        },
    ),
    "a draft waits": (
        "user_paused",
        {
            "speech start": ("user_speaking", "expect_more"),
            "first word": ("user_speaking", "expect_more"),
            "a wordless sound": ("user_paused", "expect_more"),
            "voice over playback": ("user_speaking", "expect_more"),
            "typed line": ("user_paused", ""),
            "typed to Jarvis": ("user_paused", ""),
            "stop key": ("idle", "drop_draft stop abandon"),
            "time passes": ("answer_speaking", "answer"),
            "news at a tick": ("user_paused", ""),
        },
    ),
    "a draft of nothing": (
        "user_thinking",
        {
            "speech start": ("user_speaking", "expect_more"),
            "first word": ("user_speaking", "expect_more"),
            "a wordless sound": ("user_thinking", "expect_more"),
            "voice over playback": ("user_speaking", "expect_more"),
            "typed line": ("user_thinking", ""),
            "typed to Jarvis": ("user_thinking", ""),
            "stop key": ("idle", "drop_draft stop abandon"),
            "time passes": ("idle", "answer ended"),
            "news at a tick": ("user_thinking", ""),
        },
    ),
    "a reply without sound": (
        "answer_speaking",
        {
            "speech start": ("user_speaking", "stop silence"),
            "first word": ("user_speaking", "stop silence"),
            "a wordless sound": ("user_paused", "stop silence"),
            "voice over playback": ("user_speaking", "stop silence"),
            "typed line": ("answer_speaking", ""),
            "typed to Jarvis": ("answer_speaking", "stop silence answer cut"),
            "stop key": ("idle", "stop silence cut"),
            "time passes": ("idle", "ended"),
            "news at a tick": ("answer_speaking", ""),
        },
    ),
    "a reply plays": (
        "answer_speaking",
        {
            "speech start": ("answer_speaking", ""),
            "first word": ("answer_speaking", ""),
            "a wordless sound": ("answer_speaking", ""),
            "voice over playback": ("user_speaking", "stop silence cut"),
            "typed line": ("answer_speaking", ""),
            "typed to Jarvis": ("answer_speaking", "stop silence answer cut"),
            "stop key": ("idle", "stop silence cut"),
            "time passes": ("idle", "ended"),
            "news at a tick": ("answer_speaking", ""),
        },
    ),
    "a gap in a reply": (
        "answer_speaking",
        {
            "speech start": ("answer_speaking", ""),
            "first word": ("user_speaking", "stop silence cut"),
            "a wordless sound": ("answer_speaking", "abandon"),
            "voice over playback": ("answer_speaking", ""),
            "typed line": ("answer_speaking", ""),
            "typed to Jarvis": ("answer_speaking", "stop silence answer cut"),
            "stop key": ("idle", "stop silence cut"),
            "time passes": ("idle", "ended"),
            "news at a tick": ("answer_speaking", ""),
        },
    ),
    "news without sound": (
        "interjecting",
        {
            "speech start": ("user_speaking", "stop silence"),
            "first word": ("user_speaking", "stop silence"),
            "a wordless sound": ("user_paused", "stop silence"),
            "voice over playback": ("user_speaking", "stop silence"),
            "typed line": ("interjecting", ""),
            "typed to Jarvis": ("answer_speaking", "stop silence answer"),
            "stop key": ("idle", "stop silence"),
            "time passes": ("idle", "ended"),
            "news at a tick": ("interjecting", ""),
        },
    ),
    "news plays": (
        "interjecting",
        {
            "speech start": ("interjecting", ""),
            "first word": ("interjecting", ""),
            "a wordless sound": ("interjecting", ""),
            "voice over playback": ("user_speaking", "stop silence cut"),
            "typed line": ("interjecting", ""),
            "typed to Jarvis": ("answer_speaking", "stop silence answer cut"),
            "stop key": ("idle", "stop silence cut"),
            "time passes": ("idle", "ended"),
            "news at a tick": ("interjecting", ""),
        },
    ),
}
"""Per state: its turn state, and per event the state after it and what the ports were asked."""


@pytest.fixture
async def rig():
    built = Rig(voice=True, echo_cancel=True)
    await settle()
    yield built
    for task in built.tasks:
        task.cancel()


@pytest.mark.parametrize("event", EVENTS)
@pytest.mark.parametrize("state", STATES)
async def test_the_table_of_the_turn(rig, state, event):
    await STATES[state](rig)
    await settle()
    was, expected = TABLE[state]
    assert rig.controller.state == was
    before = counts(rig)
    await EVENTS[event](rig)
    await rig.time.advance(0.1)
    after = counts(rig)
    did = " ".join(name for name in after if after[name] > before[name])
    assert (rig.controller.state, did) == expected[event]
