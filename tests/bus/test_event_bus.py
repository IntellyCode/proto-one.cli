import asyncio
import threading

from jarvis.bus import EventBus
from jarvis.contracts import (
    Event,
    PartialTranscript,
    SpeechStarted,
    StopRequested,
    UserTextSubmitted,
    VadFrame,
)


def text(i: int) -> UserTextSubmitted:
    return UserTextSubmitted(ts=float(i), text=str(i))


async def take(subscription, n: int) -> list[Event]:
    events = subscription.__aiter__()
    return [await asyncio.wait_for(anext(events), 1.0) for _ in range(n)]


async def test_delivers_in_publish_order():
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(UserTextSubmitted)
    for i in range(5):
        bus.publish(text(i))
    assert [e.text for e in await take(subscription, 5)] == ["0", "1", "2", "3", "4"]


async def test_filters_by_isinstance():
    bus = EventBus(asyncio.get_running_loop())
    stops = bus.subscribe(StopRequested)
    everything = bus.subscribe(Event)
    started = SpeechStarted(ts=1.0, utterance_id="U-1", onset_ts=0.9)
    stop = StopRequested(ts=2.0, source="key")
    bus.publish(started)
    bus.publish(stop)
    assert await take(stops, 1) == [stop]
    assert await take(everything, 2) == [started, stop]


async def test_mixed_kinds_arrive_in_publish_order():
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(VadFrame, SpeechStarted, PartialTranscript, UserTextSubmitted)
    published = [
        VadFrame(ts=1.0, prob=0.9, rms=0.02, muted=False),
        SpeechStarted(ts=2.0, utterance_id="U-1", onset_ts=1.9),
        PartialTranscript(ts=3.0, utterance_id="U-1", text="hello", words=[]),
        text(4),
        VadFrame(ts=5.0, prob=0.1, rms=0.01, muted=False),
    ]
    for event in published:
        bus.publish(event)
    assert await take(subscription, 5) == published


async def test_publish_threadsafe_delivers_from_worker_thread():
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(UserTextSubmitted)
    thread = threading.Thread(target=lambda: [bus.publish_threadsafe(text(i)) for i in range(3)])
    thread.start()
    thread.join()
    assert [e.text for e in await take(subscription, 3)] == ["0", "1", "2"]


async def test_close_detaches_and_ends_iteration():
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(UserTextSubmitted)
    bus.publish(text(0))
    subscription.close()
    bus.publish(text(1))
    assert [e.text async for e in subscription] == ["0"]


async def test_call_soon_runs_the_callback_on_the_loop_and_drops_it_after_the_loop_closes():
    loop = asyncio.get_running_loop()
    bus = EventBus(loop)
    seen: list[tuple[str, int]] = []
    thread = threading.Thread(
        target=lambda: bus.call_soon(lambda name, n: seen.append((name, n)), "a", 1)
    )
    thread.start()
    thread.join()
    await asyncio.sleep(0)
    assert seen == [("a", 1)]
    closed = asyncio.new_event_loop()
    closed.close()
    EventBus(closed).call_soon(seen.append, ("b", 2))
    assert seen == [("a", 1)]
