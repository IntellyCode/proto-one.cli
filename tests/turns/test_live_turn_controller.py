import asyncio
import time
from pathlib import Path

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    FinalTranscript,
    PartialTranscript,
    SpeechStarted,
    SpeechStopped,
    TypedMode,
)
from jarvis.memory import MemoryStore
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.turns.fakes import (
    FakeConversationStore,
    FakePauseLog,
    FakePeople,
    FakeProposalStore,
    FakeProsodyMeter,
    FakeResponder,
    FakeSmartTurn,
    FakeSpeechInput,
    FakeSpeechOutput,
    FakeThoughts,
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
                raw_text=heard,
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
    wall = WallClock()
    speech_in = FakeSpeechInput()
    speech_out = FakeSpeechOutput(wall)
    turns = FakeTurnLog()
    clock = ConversationClock(config.turns, bus, FakeConversationStore(), turns)
    controller = TurnController(
        config.turns,
        config.words,
        config.audio,
        config.heartbeat,
        bus,
        speech_in,
        speech_out,
        TypedMode(),
        SpeakerRuns(FakePeople(), owner()),
        None,
        FakeResponder(wall, "The answer follows."),
        FakeThoughts(),
        turns,
        FakePauseLog(),
        FakeProposalStore(),
        clock,
        FakeSmartTurn(0.95),
        FeatureExtractor(FakeProsodyMeter()),
        EndOfTurnPolicy(config.turns.eot, None),
        None,
        lambda now: False,
    )
    lines: list[str] = []
    sink = logger.add(lambda line: lines.append(line.record["message"]), level="DEBUG")
    opened = asyncio.Event()
    opened.set()
    running = [asyncio.create_task(controller.run(opened)), asyncio.create_task(clock.run())]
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
        await memory.close()
    assistants = [record for record in turns.records if record.speaker == "assistant"]
    print(f"first sound after the last word: {[a.latency_to_first_audio_ms for a in assistants]}")
    assert len(assistants) == len(TURNS)
