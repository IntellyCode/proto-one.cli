import asyncio
import re
import time
from pathlib import Path

import pytest
from loguru import logger

from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import FinalTranscript, PartialTranscript, SpeechStarted, SpeechStopped
from jarvis.memory import MemoryStore
from jarvis.sdk import ClaudeGateway
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.token_classifier import TokenClassifier
from tests.brain.fakes import FakeTasks
from tests.fakes.fake_embedder import FakeEmbedder
from tests.turns.fakes import (
    FakeConversationStore,
    FakePauseLog,
    FakeProposalStore,
    FakeProsodyMeter,
    FakeResponder,
    FakeSmartTurn,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeTurnLog,
    tokens,
    words,
)

TURNS = [
    "Hey Jarvis, good evening, how are you doing?",
    "Can ambiguity aversion alone explain why investors hold so few assets?",
    "Could you find what Knight wrote about uncertainty in the wiki?",
]
WORDS_PER_S = 3
FLOOR = re.compile(r"Floor line (\d+\.\d+) s after the commit")


class WallClock:
    """Wall time for the fakes that play speech."""

    def now(self) -> float:
        """Returns the wall time."""
        return time.time()

    async def sleep(self, seconds: float):
        """Waits `seconds`."""
        await asyncio.sleep(seconds)


async def speak(bus: EventBus, speech_in: FakeSpeechInput, text: str):
    """Speaks `text` at `WORDS_PER_S` with one partial a second, then stops."""
    spoken = text.split()
    start = time.time()
    bus.publish(SpeechStarted(ts=start, utterance_id="U-1", onset_ts=start))
    for count in range(WORDS_PER_S, len(spoken) + WORDS_PER_S, WORDS_PER_S):
        await asyncio.sleep(1.0)
        heard, now = " ".join(spoken[:count]), time.time()
        bus.publish(
            PartialTranscript(
                ts=now,
                utterance_id="U-1",
                text=heard,
                words=words(heard, now),
                tokens=tokens(heard, now),
            )
        )
    end = time.time()
    speech_in.final = FinalTranscript(
        ts=end,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=words(text, end),
        tokens=tokens(text, end),
        corrections=[],
        t_start=start,
        t_end=end,
        mean_confidence=None,
    )
    bus.publish(SpeechStopped(ts=end, utterance_id="U-1", offset_ts=end))


@pytest.mark.sdk
async def test_three_spoken_turns_take_the_floor_with_a_haiku_line_within_the_deadline(
    tmp_path: Path,
):
    loop = asyncio.get_running_loop()
    loop.set_task_factory(asyncio.eager_task_factory)
    defaults = JarvisConfig.load(Path("config/jarvis.yaml"))
    config = defaults.model_copy(
        update={"paths": defaults.paths.model_copy(update={"data_dir": tmp_path})}
    )
    bus = EventBus(loop)
    memory = MemoryStore(config, bus, FakeEmbedder())
    await memory.open()
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    brain = Brain(config, gateway, memory, FakeTasks(), None, None, bus, lambda: False)
    await brain.bridge.start()
    wall = WallClock()
    speech_in = FakeSpeechInput()
    speech_out = FakeSpeechOutput(wall)
    turns = FakeTurnLog()
    clock = ConversationClock(config.turns, bus, FakeConversationStore(), turns)
    controller = TurnController(
        config.turns,
        config.bridge,
        config.audio,
        config.heartbeat,
        bus,
        speech_in,
        speech_out,
        None,
        FakeResponder(wall, "The answer follows."),
        brain.bridge,
        turns,
        FakePauseLog(),
        FakeProposalStore(),
        clock,
        FakeSmartTurn(0.95),
        FeatureExtractor(TokenClassifier(config.turns.eot.hold_words), FakeProsodyMeter()),
        EndOfTurnPolicy(config.turns.eot, None),
        None,
        lambda now: False,
    )
    lines: list[str] = []
    sink = logger.add(lambda line: lines.append(line.record["message"]), level="DEBUG")
    running = [asyncio.create_task(controller.run()), asyncio.create_task(clock.run())]
    try:
        for n, text in enumerate(TURNS, start=1):
            await speak(bus, speech_in, text)
            deadline = time.monotonic() + 15
            while len(turns.records) < 2 * n and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
            while controller.state != "idle" and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
    finally:
        logger.remove(sink)
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        loop.set_task_factory(None)
        await brain.bridge.close()
        await memory.close()
    floors = [float(m.group(1)) for line in lines if (m := FLOOR.match(line))]
    bridged = [line for lane, line in speech_out.said if lane == "bridge"]
    assistants = [record for record in turns.records if record.speaker == "assistant"]
    print("\n" + "\n".join(line for line in lines if line.startswith(("Bridge", "Floor"))))
    print(f"floor after commit: {floors} s")
    print(f"first sound after the last word: {[a.latency_to_first_audio_ms for a in assistants]}")
    print(f"bridge lines: {bridged}")
    assert len(floors) == len(TURNS)
    assert len(bridged) == len(TURNS)
    assert all(floor <= config.bridge.take_deadline_s for floor in floors)
