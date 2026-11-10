import asyncio
from contextlib import suppress
from pathlib import Path

import pytest

from jarvis.audio.listening import Listening
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Event,
    ListeningChanged,
    NameHeard,
    NameHit,
    TurnRecorded,
    TurnStateChanged,
)
from tests.turns.fakes import VirtualClock, settle, turn


class Recorder:
    """Collects every event published on the bus."""

    def __init__(self, bus: EventBus):
        self._bus = bus
        self._subscription = bus.subscribe(Event)

    async def drain(self) -> list[Event]:
        """Returns the events published since the previous drain."""
        subscription, self._subscription = self._subscription, self._bus.subscribe(Event)
        subscription.close()
        return [event async for event in subscription]


class Playback:
    """The `playing` callable of `Listening`; `on` says whether a lane plays."""

    def __init__(self):
        self.on = False

    def playing(self) -> bool:
        """Returns `on`."""
        return self.on


@pytest.fixture
def config() -> JarvisConfig:
    return JarvisConfig.load(Path("config/jarvis.yaml"))


@pytest.fixture
async def live(config):
    clock = VirtualClock()
    bus = EventBus(asyncio.get_running_loop())
    recorder = Recorder(bus)
    playback = Playback()
    muted: list[bool] = []
    dropped: list[bool] = []
    listening = Listening(
        config.listen,
        bus,
        playback.playing,
        muted.append,
        lambda: dropped.append(True),
        now=clock.now,
        sleep=clock.sleep,
    )
    task = asyncio.create_task(listening.run())
    await clock.advance(0)
    yield clock, bus, recorder, playback, listening, muted, dropped
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def record(speaker: str, t_end: float) -> TurnRecorded:
    """Returns a turn recorded at `t_end` by `speaker`."""
    return TurnRecorded(
        ts=t_end,
        record=turn("C-1").model_copy(update={"speaker": speaker, "t_end": t_end}),
    )


def name_hit() -> NameHit:
    """Returns a hit for the name at 1.0 s."""
    return NameHit(
        token="Jarvis",
        start_ts=1.0,
        end_ts=1.5,
        sentence_start_ts=1.0,
        keep_start_ts=0.7,
        confidence=0.9,
    )


def hears_name(ts: float) -> NameHeard:
    """Returns a name event for the open utterance."""
    return NameHeard(ts=ts, utterance_id="U-1", hit=name_hit())


def moved(new: str) -> TurnStateChanged:
    """Returns a turn state transition to `new`."""
    return TurnStateChanged(ts=0.0, old="idle", new=new)


def last_change(events: list[Event]) -> ListeningChanged:
    """Returns the latest listening change among `events`."""
    changes = [event for event in events if isinstance(event, ListeningChanged)]
    return changes[-1]


async def test_the_idle_deadline_closes_the_gate(live, config):
    clock, _, recorder, _, listening, muted, dropped = live
    await clock.advance(config.listen.idle_s - 1)
    assert not listening.muted
    await clock.advance(2)
    assert listening.muted
    assert muted == [True]
    assert dropped == [True]
    change = last_change(await recorder.drain())
    assert (change.muted, change.reason) == (True, "idle")


async def test_a_user_turn_moves_the_idle_deadline(live, config):
    clock, bus, _, _, listening, _, _ = live
    await clock.advance(config.listen.idle_s - 1)
    bus.publish(record("user", clock.now()))
    await settle()
    await clock.advance(2)
    assert not listening.muted
    await clock.advance(config.listen.idle_s)
    assert listening.muted


async def test_an_assistant_turn_leaves_the_deadline_in_place(live, config):
    clock, bus, _, _, listening, _, _ = live
    bus.publish(record("assistant", clock.now() + 1000))
    await settle()
    await clock.advance(config.listen.idle_s + 1)
    assert listening.muted


async def test_the_idle_deadline_waits_for_the_reply_record(live, config):
    clock, bus, recorder, playback, listening, _, _ = live
    playback.on = True
    await clock.advance(config.listen.idle_s + 1)
    assert not listening.muted
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert listening.muted
    assert last_change(await recorder.drain()).reason == "idle"


async def test_the_mute_tool_closes_at_the_acknowledging_reply(live):
    clock, bus, recorder, _, listening, _, _ = live
    listening.request_mute("said_for_else")
    assert not listening.muted
    bus.publish(record("user", clock.now()))
    await settle()
    assert not listening.muted
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert listening.muted
    assert last_change(await recorder.drain()).reason == "said_for_else"


async def test_the_mute_tool_closes_when_a_silent_reply_ends(live):
    clock, bus, recorder, _, listening, _, _ = live
    bus.publish(TurnStateChanged(ts=clock.now(), old="idle", new="answer_speaking"))
    listening.request_mute("said_for_else")
    await settle()
    assert not listening.muted
    bus.publish(TurnStateChanged(ts=clock.now(), old="answer_speaking", new="idle"))
    await settle()
    assert listening.muted
    assert last_change(await recorder.drain()).reason == "said_for_else"


async def test_the_mute_tool_closes_after_the_speech_of_a_spoken_reply(live):
    clock, bus, recorder, _, listening, _, _ = live
    bus.publish(TurnStateChanged(ts=clock.now(), old="idle", new="answer_speaking"))
    listening.request_mute("said_for_else")
    await settle()
    assert not listening.muted
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert listening.muted
    bus.publish(TurnStateChanged(ts=clock.now(), old="answer_speaking", new="idle"))
    await settle()
    changes = [e for e in await recorder.drain() if isinstance(e, ListeningChanged)]
    assert [(c.muted, c.reason) for c in changes] == [(True, "said_for_else")]


async def test_the_tool_mute_clears_after_one_reply(live):
    clock, bus, _, _, listening, _, _ = live
    listening.request_mute("said_for_else")
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert listening.muted
    listening.set_owner_muted(False)
    assert not listening.muted
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert not listening.muted


async def test_the_m_key_closes_and_opens_the_gate(live, config):
    clock, _, recorder, _, listening, muted, dropped = live
    listening.set_owner_muted(True)
    assert listening.muted
    assert muted == [True]
    assert dropped == [True]
    listening.set_owner_muted(False)
    assert not listening.muted
    assert muted == [True, False]
    changes = [event for event in await recorder.drain() if isinstance(event, ListeningChanged)]
    assert [(change.muted, change.reason) for change in changes] == [
        (True, "owner"),
        (False, "owner"),
    ]
    await clock.advance(config.listen.idle_s - 1)
    assert not listening.muted
    await clock.advance(2)
    assert listening.muted


async def test_the_name_opens_the_gate_and_restarts_the_deadline(live, config):
    clock, bus, recorder, _, listening, _, _ = live
    listening.set_owner_muted(True)
    bus.publish(hears_name(clock.now()))
    await settle()
    assert not listening.muted
    assert last_change(await recorder.drain()).reason == "name"
    await clock.advance(config.listen.idle_s - 1)
    assert not listening.muted
    await clock.advance(2)
    assert listening.muted


async def test_an_owner_toggle_clears_the_tool_mute(live):
    clock, bus, recorder, _, listening, _, _ = live
    listening.request_mute("said_for_else")
    listening.set_owner_muted(True)
    listening.set_owner_muted(False)
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert not listening.muted
    changes = [event for event in await recorder.drain() if isinstance(event, ListeningChanged)]
    assert [(change.muted, change.reason) for change in changes] == [
        (True, "owner"),
        (False, "owner"),
    ]


async def test_the_name_heard_clears_the_tool_mute(live):
    clock, bus, recorder, _, listening, _, _ = live
    listening.request_mute("said_for_else")
    bus.publish(hears_name(clock.now()))
    await settle()
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert not listening.muted
    assert [event for event in await recorder.drain() if isinstance(event, ListeningChanged)] == []


async def test_the_idle_deadline_waits_for_the_user_turn(live, config):
    clock, bus, recorder, _, listening, _, _ = live
    bus.publish(moved("user_speaking"))
    await settle()
    await clock.advance(config.listen.idle_s + 1)
    assert not listening.muted
    bus.publish(moved("user_paused"))
    await settle()
    await clock.advance(config.listen.idle_s)
    assert not listening.muted
    assert [event for event in await recorder.drain() if isinstance(event, ListeningChanged)] == []
    bus.publish(record("user", clock.now()))
    await settle()
    bus.publish(moved("answer_speaking"))
    await settle()
    await clock.advance(config.listen.idle_s - 1)
    assert not listening.muted
    await clock.advance(2)
    assert listening.muted
    change = last_change(await recorder.drain())
    assert (change.muted, change.reason) == (True, "idle")


async def test_a_name_that_opens_the_gate_marks_the_wake_until_the_reply(live):
    clock, bus, _, _, listening, _, _ = live
    listening.set_owner_muted(True)
    bus.publish(hears_name(clock.now()))
    await settle()
    assert listening.woken_by_name
    bus.publish(record("user", clock.now()))
    await settle()
    assert listening.woken_by_name
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert not listening.woken_by_name


async def test_a_name_in_an_open_conversation_is_no_wake(live):
    clock, bus, _, _, listening, _, _ = live
    bus.publish(hears_name(clock.now()))
    await settle()
    assert not listening.woken_by_name


async def test_a_mute_after_a_false_wake_ends_the_wake(live):
    clock, bus, _, _, listening, _, _ = live
    listening.set_owner_muted(True)
    bus.publish(hears_name(clock.now()))
    await settle()
    listening.request_mute("said_for_else")
    bus.publish(record("assistant", clock.now()))
    await settle()
    assert listening.muted
    assert not listening.woken_by_name


