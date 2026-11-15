import asyncio
import time
from pathlib import Path

import pytest

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import Responder
from jarvis.brain.responder_session import ResponderSession
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import AnswerUnit, FinalTranscript, Person, Word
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
from tests.turns.fakes import FakePeople, label

DENIS_WORDS = "Max, shall we have lunch at one or at two today?"
VARGA_WORDS = "At one, I am hungry already, and then we walk to the market."
VARGA = Person(person_id="PN-L", name="Varga", guest_number=1, created_ts=1.0, last_spoken_ts=None)


class SilentVoice:
    """The voice the mind's reply would reach; this test reads the mind directly."""

    last_humour_types: list[str] = []
    connection_trouble = False

    def connection_line(self) -> str:
        """Returns the connection-trouble line."""
        return "The connection dropped."


def exchange(start: float) -> tuple[FinalTranscript, list]:
    """Returns Denis's question and Varga's answer as one utterance, with their segment labels."""
    spoken = f"{DENIS_WORDS} {VARGA_WORDS}".split()
    words = [
        Word(text=word, start_ts=start + 0.3 * i, end_ts=start + 0.3 * i + 0.25)
        for i, word in enumerate(spoken)
    ]
    turn_s = start + 0.3 * len(DENIS_WORDS.split()) - 0.02
    final = FinalTranscript(
        ts=words[-1].end_ts,
        utterance_id="U-live",
        text=" ".join(spoken),
        raw_text=" ".join(spoken),
        words=words,
        tokens=[],
        corrections=[],
        t_start=start,
        t_end=words[-1].end_ts,
        mean_confidence=0.95,
    )
    labels = [
        label("Denis", start, turn_s),
        label("Varga", turn_s, words[-1].end_ts, person_id=VARGA.person_id),
    ]
    return final, labels


@pytest.mark.sdk
async def test_an_exchange_between_two_speakers_reaches_the_mind_and_gets_nothing(
    tmp_path: Path, monkeypatch
):
    defaults = JarvisConfig.load(Path("config/jarvis.yaml"))
    config = defaults.model_copy(
        update={"paths": defaults.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    bus = EventBus(asyncio.get_running_loop())
    memory = MemoryStore(config, bus, FakeEmbedder())
    await memory.open()
    await memory.persons.add(VARGA)
    owner = OwnerName(memory.persons)
    await owner.learn("Denis")
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    run_dir = config.paths.data_dir / "run"
    prompts = PromptLibrary(config.paths.config_dir / "prompts", run_dir, owner, "Jarvis")
    tasks = FakeTasks()
    personality = Personality(config, memory, owner)
    context = ContextAssembler(
        personality,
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
        present=dict,
    )
    denis = await memory.persons.get("owner")
    people = FakePeople([denis, VARGA])
    speakers = SpeakerRuns(people, owner)
    holder: list[Responder] = []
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
        lambda name, args, result: holder[0].record_action(name, args, result),
        people=people,
        task_tools=make_task_tools(tasks, memory.turns, speakers=speakers),
    )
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
    asked: list[str] = []
    stream = ResponderSession.stream

    def recorded(session, text, turn_context):
        asked.append(text)
        return stream(session, text, turn_context)

    monkeypatch.setattr(ResponderSession, "stream", recorded)
    clock = ConversationClock(config.turns, bus, memory.conversations, memory.turns)
    recorder = TurnRecorder(memory.turns, bus, clock, "voice", time.time)
    await responder.start()
    final, labels = exchange(time.time() - 10)
    people.by_utterance[final.utterance_id] = labels
    turns = await recorder.voice_user("T-live", "confident", final, speakers.heard(final))
    answer = "".join(
        [
            event.text
            async for event in responder.mind(turns[-1])
            if isinstance(event, AnswerUnit)
        ]
    )
    stored = await memory.turns.conversation(turns[-1].conversation_id)
    names = {p.person_id: p.name for p in await memory.persons.persons()}
    system = next((run_dir / "responder").glob("responder-*.md")).read_text()
    await responder.close()
    await memory.close()
    print(f"mind prompt:\n{asked[-1]}")
    print(f"answer: {answer!r}")
    print("turn rows:", [(row.person_id, names[row.person_id], row.text) for row in stored])
    stepping_back = (
        "Speech that belongs elsewhere gets the reply `<|nothing|>` together with a call to "
        "`mute`"
    )
    assert "[tag]: text" in system and stepping_back in system
    assert asked[-1].startswith("[Context]: Channel: spoken.\n[Context]: Present: Denis, Varga.")
    assert f"[Person: Denis]: {DENIS_WORDS}\n[Person: Varga]: {VARGA_WORDS}" in asked[-1]
    assert [(names[row.person_id], row.text) for row in stored] == [
        ("Denis", DENIS_WORDS),
        ("Varga", VARGA_WORDS),
    ]
    assert answer.strip() == "<|nothing|>"
