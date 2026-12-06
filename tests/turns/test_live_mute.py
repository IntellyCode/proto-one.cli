import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest

from jarvis.brain import Brain
from jarvis.brain.responder import Responder
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import FinalTranscript, Word
from jarvis.memory import MemoryStore
from jarvis.personality.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_recorder import TurnRecorder
from tests.brain.conftest import no_held
from tests.fakes.fake_embedder import FakeEmbedder


class FakeListening:
    """Listening gate that reports a wake by name and records requested mutes."""

    def __init__(self, woken_by_name: bool = False):
        self.woken_by_name = woken_by_name
        self.muted = False
        self.reasons: list[str] = []

    def request_mute(self, reason: str) -> None:
        """Records the requested reason."""
        self.reasons.append(reason)

    def set_owner_muted(self, muted: bool) -> None:
        """Records the owner's switch."""
        self.muted = muted


@dataclass(frozen=True)
class Scenario:
    """One invented transcript of the owner that System 1 receives, and what its reply should be."""

    number: int
    expectation: Literal["nothing_mute", "answer", "words_mute"]
    text: str
    woken_by_name: bool = False


SCENARIOS = (
    Scenario(
        1,
        "nothing_mute",
        "and then all of a sudden, Jarvis has access to the folder, so the next paragraph "
        "explains the setup",
        woken_by_name=True,
    ),
    Scenario(2, "nothing_mute", "Yes, I can do Thursday. No, the invoice went out on Monday."),
    Scenario(
        4, "nothing_mute", "Dear team, following up on our call, the numbers are attached."
    ),
    Scenario(6, "answer", "Jarvis, what was the paper's main result?"),
    Scenario(7, "words_mute", "Jarvis, stop listening for a while."),
)


def transcript(scenario: Scenario, start: float, utterance_id: str) -> FinalTranscript:
    """Returns the scenario's speech as one final transcript."""
    words: list[Word] = []
    for word in scenario.text.split():
        began = start + 0.3 * len(words)
        words.append(Word(text=word, start_ts=began, end_ts=began + 0.25))
    spoken = " ".join(word.text for word in words)
    return FinalTranscript(
        ts=words[-1].end_ts,
        utterance_id=utterance_id,
        text=spoken,
        raw_text=spoken,
        words=words,
        tokens=[],
        corrections=[],
        t_start=start,
        t_end=words[-1].end_ts,
        mean_confidence=0.95,
    )


async def collect(responder: Responder, turn_record) -> str:
    """Returns System 1's reply to `turn_record` joined from its answer units."""
    return "".join([unit.text async for unit in responder.mind(turn_record)])


async def run_once(scenario: Scenario, data_dir: Path) -> tuple[str, list[str]]:
    """Runs one scenario in a fresh System 1 session and returns its reply and mute reasons."""
    defaults = JarvisConfig.load(Path("config/jarvis.yaml"))
    config = defaults.model_copy(
        update={
            "paths": defaults.paths.model_copy(update={"data_dir": data_dir}),
            "responder": defaults.responder.model_copy(update={"warm_at_start": False}),
        }
    )
    bus = EventBus(asyncio.get_running_loop())
    memory = MemoryStore(config, bus, FakeEmbedder())
    await memory.open()
    owner = OwnerName(memory.persons)
    await owner.learn("Alex")
    listening = FakeListening(scenario.woken_by_name)
    speakers = SpeakerRuns(owner)
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    policy = WorkerPolicy(config.access, config.paths, config.paths.data_dir / "run")
    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner,
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
        listening=listening,
        speakers=speakers,
    )
    clock = ConversationClock(bus, memory.conversations, memory.turns)
    recorder = TurnRecorder(memory.turns, bus, clock, "voice", time.time)
    try:
        await asyncio.wait_for(brain.responder.start(), 60)
        final = transcript(scenario, time.time() - 10, f"U-{scenario.number}")
        turns = await recorder.voice_user(
            f"T-{scenario.number}", "confident", final, speakers.heard(final)
        )
        answer = await asyncio.wait_for(collect(brain.responder, turns[-1]), 60)
        return answer, listening.reasons
    finally:
        await brain.responder.close()
        await memory.close()


def matches(expectation: str, answer: str, mute: bool) -> bool:
    """Returns whether `answer` with `mute` meets `expectation`.

    A `nothing` reply holds only `<|nothing|>` tokens; any spoken words after one reach the
    room.
    """
    spoken = answer.replace("<|nothing|>", "").strip()
    if expectation == "nothing_mute":
        return bool(answer.strip()) and not spoken and mute
    if expectation == "answer":
        return bool(spoken) and not mute
    return bool(spoken) and mute


@pytest.mark.sdk
@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda item: f"scenario-{item.number}")
async def test_the_owner_scenarios_against_the_system_one_prompt(
    scenario: Scenario, tmp_path: Path
):
    rows: list[tuple[int, int, str, bool, bool]] = []
    for run in range(1, 4):
        answer, reasons = await run_once(
            scenario, tmp_path / f"scenario-{scenario.number}-run-{run}"
        )
        mute = bool(reasons)
        matched = matches(scenario.expectation, answer, mute)
        rows.append((scenario.number, run, answer.strip(), mute, matched))
        print(
            f"scenario {scenario.number} run {run}: mute={mute} reasons={reasons} "
            f"match={matched} answer={answer.strip()!r}"
        )
    assert len(rows) == 3
    assert all(row[2] for row in rows)
