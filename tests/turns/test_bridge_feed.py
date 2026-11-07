from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import PartialTranscript
from jarvis.turns.bridge_feed import BridgeFeed
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.turn_recorder import TurnRecorder
from tests.turns.fakes import (
    FakeBridge,
    FakeConversationStore,
    FakeFaceSource,
    FakeTurnLog,
    RecordingBus,
    VirtualClock,
    human,
)

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")


def partial(text: str, ts: float) -> PartialTranscript:
    return PartialTranscript(ts=ts, utterance_id="U-1", text=text, words=[])


async def test_a_due_partial_hands_the_bridge_a_snapshot():
    time, bus, log = VirtualClock(), RecordingBus(), FakeTurnLog()
    clock = ConversationClock(CONFIG.turns, bus, FakeConversationStore(), log, time.now)
    recorder = TurnRecorder(log, bus, clock, "voice", time.now)
    earlier = await recorder.text_user("hello", time.now())
    faces = FakeFaceSource(time, None)
    faces.state = human(activity="typing")
    bridge = FakeBridge()
    feed = BridgeFeed(CONFIG.bridge, bridge, faces, recorder)
    now = time.now()
    feed.offer(partial("what is", now), now, False)
    feed.offer(partial("what is the plan", now), now, False)
    feed.offer(partial("what is the plan for", now + 0.5), now + 0.5, False)
    feed.offer(partial("what is the plan for today", now + 1), now + 1, False)
    feed.offer(partial("what is the plan for today then", now + 1.3), now + 1.3, True)
    assert [s.partial_text for s in bridge.snapshots] == [
        "what is the plan",
        "what is the plan for today",
        "what is the plan for today then",
    ]
    snapshot = bridge.snapshots[0]
    assert (snapshot.last_turns, snapshot.gaze) == ([earlier], "screen")
    assert snapshot.activity == "typing"
    assert snapshot.memory_hint == ""


def test_without_faces_the_snapshot_has_no_gaze():
    time, bus, log = VirtualClock(), RecordingBus(), FakeTurnLog()
    clock = ConversationClock(CONFIG.turns, bus, FakeConversationStore(), log, time.now)
    bridge = FakeBridge()
    feed = BridgeFeed(CONFIG.bridge, bridge, None, TurnRecorder(log, bus, clock, "voice", time.now))
    feed.offer(partial("what is the plan", time.now()), time.now(), False)
    (snapshot,) = bridge.snapshots
    assert (snapshot.last_turns, snapshot.gaze, snapshot.activity) == ([], None, None)


async def test_the_floor_hands_the_bridge_the_final_words():
    time, bus, log = VirtualClock(), RecordingBus(), FakeTurnLog()
    clock = ConversationClock(CONFIG.turns, bus, FakeConversationStore(), log, time.now)
    bridge = FakeBridge()
    bridge.ready = "Right, the plan."
    feed = BridgeFeed(CONFIG.bridge, bridge, None, TurnRecorder(log, bus, clock, "voice", time.now))
    assert await feed.floor("what is the plan", time.now()) == "Right, the plan."
    assert bridge.takes == ["what is the plan"]
