import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import Responder
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import FinalTranscript, HandoverState, Person, SpeakerLabel, Word
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_recorder import TurnRecorder
from tests.brain.fakes import FakeTasks, make_task_tools
from tests.fakes.fake_embedder import FakeEmbedder
from tests.turns.fakes import FakePeople, label, turn

MARA = Person(
    person_id="PN-M", name="Mara", guest_number=1, created_ts=1.0, last_spoken_ts=None
)
THEO = Person(
    person_id="PN-T", name="Theo", guest_number=2, created_ts=1.0, last_spoken_ts=None
)

PRIOR_USER = "What was the main result of the paper on stable matching we discussed?"
PRIOR_ASSISTANT = (
    "The main result is that deferred acceptance always yields a stable match, and it is "
    "strategy-proof for the proposing side."
)
PRIOR_LINES = (
    f"[Person: Denis]: {PRIOR_USER}",
    f"[Said aloud]: {PRIOR_ASSISTANT}",
)


class SilentVoice:
    """The voice the mind's reply would reach; this check reads the mind directly."""

    last_humour_types: list[str] = []
    connection_trouble = False

    def connection_line(self) -> str:
        """Returns the connection-trouble line."""
        return "The connection dropped."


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
    """One invented transcript System 1 receives, and what its reply should be."""

    number: int
    expectation: Literal["nothing_mute", "nothing", "answer", "words_mute"]
    runs: tuple[tuple[str, str, str], ...]
    present: tuple[str, ...] = ("owner",)
    woken_by_name: bool = False
    prior: bool = False


SCENARIOS = (
    Scenario(
        1,
        "nothing_mute",
        (
            (
                "Denis",
                "owner",
                "and then all of a sudden, Jarvis has access to the folder, so the next "
                "paragraph explains the setup",
            ),
        ),
        woken_by_name=True,
    ),
    Scenario(
        2,
        "nothing_mute",
        (("Denis", "owner", "Yes, I can do Thursday. No, the invoice went out on Monday."),),
    ),
    Scenario(
        3,
        "nothing_mute",
        (
            ("Mara", "PN-M", "Are we still walking on Saturday?"),
            ("Theo", "PN-T", "Yes, if the rain holds off."),
            ("Mara", "PN-M", "Then I'll bring the thermos."),
        ),
        present=("owner", "PN-M", "PN-T"),
    ),
    Scenario(
        4,
        "nothing_mute",
        (
            (
                "Denis",
                "owner",
                "Dear team, following up on our call, the numbers are attached.",
            ),
        ),
    ),
    Scenario(
        5,
        "nothing",
        (("Denis", "owner", "Can you pass me the charger?"),),
        present=("owner", "PN-M"),
        prior=True,
    ),
    Scenario(
        6,
        "answer",
        (("Denis", "owner", "Jarvis, what was the paper's main result?"),),
    ),
    Scenario(
        7,
        "words_mute",
        (("Denis", "owner", "Jarvis, stop listening for a while."),),
    ),
    Scenario(
        8,
        "answer",
        (("Mara", "PN-M", "Jarvis, what's the weather like?"),),
        present=("owner", "PN-M"),
    ),
)


def transcript(
    scenario: Scenario, start: float, utterance_id: str
) -> tuple[FinalTranscript, list[SpeakerLabel]]:
    """Returns the scenario's speech as one final transcript and its segment labels."""
    words: list[Word] = []
    labels: list[SpeakerLabel] = []
    for display, person_id, text in scenario.runs:
        first = len(words)
        for word in text.split():
            began = start + 0.3 * len(words)
            words.append(Word(text=word, start_ts=began, end_ts=began + 0.25))
        labels.append(label(display, words[first].start_ts, words[-1].end_ts, person_id=person_id))
    spoken = " ".join(word.text for word in words)
    final = FinalTranscript(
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
    return final, labels


async def seed_prior(memory: MemoryStore, conversation_id: str) -> None:
    """Records the paper exchange the passing remark follows."""
    question = turn(conversation_id, PRIOR_USER).model_copy(
        update={"turn_id": "T-prior-question"}
    )
    answer = question.model_copy(
        update={
            "turn_id": "T-prior-answer",
            "speaker": "assistant",
            "text": PRIOR_ASSISTANT,
        }
    )
    await memory.turns.append(question)
    await memory.turns.append(answer)


async def collect(responder: Responder, turn_record) -> str:
    """Returns System 1's reply to `turn_record` joined from its answer units."""
    return "".join([unit.text async for unit in responder.mind(turn_record)])


async def run_once(
    scenario: Scenario, data_dir: Path
) -> tuple[str, list[str], list[str]]:
    """Runs one scenario in a fresh System 1 session and returns its reply, mutes and actions."""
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
    await owner.learn("Denis")
    for person in (MARA, THEO):
        if person.person_id in scenario.present:
            await memory.persons.add(person)
    denis = await memory.persons.get("owner")
    roster = [denis, *(p for p in (MARA, THEO) if p.person_id in scenario.present)]
    run_dir = config.paths.data_dir / "run"
    prompts = PromptLibrary(config.paths.config_dir / "prompts", run_dir, owner, "Jarvis")
    tasks = FakeTasks()
    listening = FakeListening(scenario.woken_by_name)
    context = ContextAssembler(
        Personality(config, memory, owner),
        memory.retriever,
        memory.embedder,
        memory.memories,
        memory.turns,
        tasks,
        memory.tasks,
        None,
        memory.proposals,
        None,
        prompts,
        memory.persons,
        owner,
        config,
        listening,
        present=dict,
    )
    people = FakePeople(roster)
    speakers = SpeakerRuns(people, owner)
    holder: list[Responder] = []
    actions: list[str] = []

    def on_action(name: str, args: dict[str, object], result: str) -> None:
        actions.append(name)
        holder[0].record_action(name, args, result)

    tools = JarvisTools(
        tasks,
        context,
        lambda: holder[0].origin,
        None,
        memory.memories,
        memory.turns,
        memory.embedder,
        None,
        lambda: holder[0].job_id,
        on_action,
        listening=listening,
        people=people,
        task_tools=make_task_tools(tasks, memory.turns, speakers=speakers),
    )
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    responder = Responder(
        gateway,
        context,
        tools,
        ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd),
        HearingNotes(bus, config.audio.unsure_confidence),
        config.responder,
        bus,
        run_dir / "responder",
        owner,
        voice=SilentVoice(),
        speakers=speakers,
    )
    holder.append(responder)
    clock = ConversationClock(config.turns, bus, memory.conversations, memory.turns)
    recorder = TurnRecorder(memory.turns, bus, clock, "voice", time.time)
    if scenario.prior:
        conversation_id = await recorder.conversation(time.time())
        await seed_prior(memory, conversation_id)
        responder.restore(
            HandoverState(summary=None, lines=list(PRIOR_LINES), pending=[]),
            conversation_id,
        )
    try:
        await asyncio.wait_for(responder.start(), 60)
        final, labels = transcript(scenario, time.time() - 10, f"U-{scenario.number}")
        people.by_utterance[final.utterance_id] = labels
        turns = await recorder.voice_user(
            f"T-{scenario.number}", "confident", final, speakers.heard(final)
        )
        answer = await asyncio.wait_for(collect(responder, turns[-1]), 60)
        return answer, listening.reasons, actions
    finally:
        await responder.close()
        await memory.close()


def matches(expectation: str, answer: str, mute: bool) -> bool:
    """Returns whether `answer` with `mute` meets `expectation`.

    A `nothing` reply holds only `<|nothing|>` tokens; any spoken words after one reach the
    room.
    """
    spoken = answer.replace("<|nothing|>", "").strip()
    if expectation == "nothing_mute":
        return bool(answer.strip()) and not spoken and mute
    if expectation == "nothing":
        return bool(answer.strip()) and not spoken and not mute
    if expectation == "answer":
        return bool(spoken) and not mute
    return bool(spoken) and mute


@pytest.mark.sdk
@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda item: f"scenario-{item.number}")
async def test_the_eight_scenarios_against_the_system_one_prompt(
    scenario: Scenario, tmp_path: Path
):
    rows: list[tuple[int, int, str, bool, bool]] = []
    for run in range(1, 4):
        answer, reasons, actions = await run_once(
            scenario, tmp_path / f"scenario-{scenario.number}-run-{run}"
        )
        mute = "mute" in actions
        matched = matches(scenario.expectation, answer, mute)
        rows.append((scenario.number, run, answer.strip(), mute, matched))
        print(
            f"scenario {scenario.number} run {run}: mute={mute} reasons={reasons} "
            f"match={matched} answer={answer.strip()!r}"
        )
    assert len(rows) == 3
    assert all(row[2] for row in rows)
