import asyncio

from jarvis.brain.room import Room
from jarvis.bus import EventBus
from jarvis.contracts import PlaybackChanged, SpeechAbandoned, SpeechStarted, SpeechStopped


async def settled() -> None:
    await asyncio.sleep(0.01)


async def test_the_room_is_quiet_until_someone_starts_to_speak():
    bus = EventBus(asyncio.get_running_loop())
    room = Room(bus)
    room.start()
    try:
        assert room.quiet()
        bus.publish(SpeechStarted(ts=1.0, utterance_id="U-1", onset_ts=1.0))
        await settled()
        assert not room.quiet()
        bus.publish(SpeechStopped(ts=2.0, utterance_id="U-1", offset_ts=2.0))
        await settled()
        assert room.quiet()
    finally:
        await room.close()


async def test_jarvis_audio_starting_to_play_clears_a_speech_start_that_never_stopped():
    bus = EventBus(asyncio.get_running_loop())
    room = Room(bus)
    room.start()
    try:
        bus.publish(SpeechStarted(ts=1.0, utterance_id="U-1", onset_ts=1.0))
        await settled()
        bus.publish(PlaybackChanged(ts=2.0, playing=False, utterance_id="U-1"))
        await settled()
        assert not room.quiet()
        bus.publish(PlaybackChanged(ts=3.0, playing=True, utterance_id="U-2"))
        await settled()
        assert room.quiet()
    finally:
        await room.close()


async def test_an_abandoned_utterance_leaves_the_room_quiet():
    bus = EventBus(asyncio.get_running_loop())
    room = Room(bus)
    room.start()
    try:
        bus.publish(SpeechStarted(ts=1.0, utterance_id="U-1", onset_ts=1.0))
        await settled()
        assert not room.quiet()
        bus.publish(SpeechAbandoned(ts=2.0))
        await settled()
        assert room.quiet()
    finally:
        await room.close()


async def test_a_closed_room_follows_nothing_more():
    bus = EventBus(asyncio.get_running_loop())
    room = Room(bus)
    room.start()
    await room.close()
    bus.publish(SpeechStarted(ts=1.0, utterance_id="U-1", onset_ts=1.0))
    await settled()
    assert room.quiet()
