import asyncio
import base64

import cv2
import numpy as np
import pytest
from claude_agent_sdk import tool
from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.contracts import Person, SpeakerLabel, TurnRecord
from jarvis.memory import MemoryStore
from jarvis.sdk.tool_reply import text
from tests.brain.fakes import FakeLexicon, FakeTasks, make_task_tools
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import turn
from tests.turns.fakes import FakePeople, drain

ALEX = Person(
    person_id="owner", name="Alex", guest_number=None, created_ts=1.0, last_spoken_ts=None
)


class FakeFrames:
    """Frame provider holding fixed `(timestamp, RGB)` pairs, newest first."""

    def __init__(self, frames: list[tuple[float, np.ndarray]]):
        self.frames = frames
        self.requests: list[int] = []

    def __call__(self, n: int) -> list[tuple[float, np.ndarray]]:
        """Records `n` and returns up to `n` frames."""
        self.requests.append(n)
        return self.frames[:n]


@pytest.fixture
def frames() -> FakeFrames:
    red = np.zeros((48, 64, 3), np.uint8)
    red[..., 0] = 255
    blue = np.zeros((48, 64, 3), np.uint8)
    blue[..., 2] = 255
    return FakeFrames([(1_000.5, blue), (1_000.0, red)])


class CountingEmbedder(FakeEmbedder):
    """`FakeEmbedder` that records the texts it embeds as documents."""

    def __init__(self):
        self.documented: list[str] = []

    async def documents(self, texts: list[str]):
        """Records `texts` and returns their vectors."""
        self.documented += texts
        return await super().documents(texts)


@pytest.fixture
def embedder() -> CountingEmbedder:
    return CountingEmbedder()


@pytest.fixture
def lexicon() -> FakeLexicon:
    return FakeLexicon()


def make_tools(
    tasks: FakeTasks,
    context: ContextAssembler,
    memory: MemoryStore,
    embedder: FakeEmbedder,
    frames: FakeFrames | None,
    lexicon: FakeLexicon | None,
) -> JarvisTools:
    return JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        frames,
        memory.memories,
        memory.turns,
        embedder,
        lexicon,
        lambda: "responder-7",
        lambda name, args, result: None,
        task_tools=make_task_tools(tasks, memory.turns),
    )


@pytest.fixture
def tools(tasks, context, memory, embedder, frames, lexicon) -> JarvisTools:
    return make_tools(tasks, context, memory, embedder, frames, lexicon)


def by_name(tools: JarvisTools, name: str):
    return next(definition for definition in tools.tools if definition.name == name)


def text_of(result: dict) -> str:
    return result["content"][0]["text"]


async def save(memory: MemoryStore, tools: JarvisTools) -> dict:
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(
        turn("T-4", "C-1", 1_000.0, "Remember that I liked both answers, okay?", speaker="user")
    )
    return await by_name(tools, "remember").handler(
        {"about": "outcome", "hint": "the two finished wiki answers"}
    )


@pytest.mark.parametrize("with_lexicon", [True, False])
async def test_remember_marks_the_current_turn_with_its_exact_words(
    tasks, context, memory, embedder, frames, lexicon, with_lexicon, monkeypatch
):
    tools = make_tools(
        tasks, context, memory, embedder, frames, lexicon if with_lexicon else None
    )
    applied = []
    apply = memory.memories.apply

    async def recording(ops, author, run_id, vectors=None):
        applied.append((author, run_id, vectors))
        return await apply(ops, author, run_id, vectors)

    monkeypatch.setattr(memory.memories, "apply", recording)
    assert text_of(await save(memory, tools)) == (
        "Saved. You already said so; the reply ends here unless more was asked."
    )
    [note] = await memory.memories.by_kind(["note"])
    assert note.text == "Remember that I liked both answers, okay?"
    assert note.attrs == {
        "about": "outcome",
        "hint": "the two finished wiki answers",
        "quote": "Remember that I liked both answers, okay?",
        "turn_id": "T-4",
        "conversation_id": "C-1",
        "pinned": False,
        "source": "owner",
    }
    assert (note.importance, note.confidence, note.source_turn_ids) == (0.9, 1.0, ["T-4"])
    [(author, run_id, vectors)] = applied
    assert (author, run_id, vectors.shape) == ("responder", "responder-7", (1, 768))
    assert embedder.documented == ["Remember that I liked both answers, okay?"]
    assert lexicon.corrections == []


async def test_marker_serves_recall_in_its_conversation_alone(tools, memory):
    await save(memory, tools)
    [note] = await memory.memories.by_kind(["note"])
    owner = {"present": {"owner": "assumed"}, "turn_text": "liked both answers"}
    here = await memory.retriever.recall("liked both answers", "C-1", 8, 900, **owner)
    later = await memory.retriever.recall("liked both answers", "C-2", 8, 900, **owner)
    assert note.id in {item.ref for item in here}
    assert note.id not in {item.ref for item in later}


async def test_remember_pins_when_the_owner_asks(tools, memory):
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(
        turn("T-4", "C-1", 1_000.0, "Always keep my extension in mind.", speaker="user")
    )
    await by_name(tools, "remember").handler({"about": "preference", "pin": True})
    [note] = await memory.memories.by_kind(["note"])
    assert note.attrs["pinned"] is True


async def test_lexicon_correct_records_the_correction_for_the_current_turn(
    tools: JarvisTools, lexicon: FakeLexicon
):
    result = await by_name(tools, "lexicon_correct").handler(
        {"heard": "nation", "meant": "Knightian"}
    )
    assert text_of(result) == "Saved: nation now reads as Knightian."
    assert lexicon.corrections == [("nation", "Knightian", "T-4")]


async def test_task_status_lists_only_the_tasks_system_one_started(
    tools: JarvisTools, tasks: FakeTasks
):
    await by_name(tools, "start_task").handler(
        {
            "said": "q",
            "question": "q",
            "done_when": "the answer",
            "effort": "low",
            "model": "sonnet",
        }
    )
    other = tasks.records[0].model_copy(update={"task_id": "K-2", "started_by": "reflection"})
    tasks.records.append(other)
    listing = text_of(await by_name(tools, "task_status").handler({}))
    assert "K-2" not in listing and listing.count("\n") == 0


async def test_a_call_reports_its_result_and_waits_for_the_hold(
    tasks, context, memory, embedder
):
    seen = []
    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: seen.append((name, args, result)),
        task_tools=make_task_tools(tasks, memory.turns),
    )
    hold = asyncio.get_running_loop().create_future()
    tools.hold = hold
    status = by_name(tools, "task_status")
    call = asyncio.create_task(status.handler({}))
    await drain()
    assert not call.done() and seen == []
    hold.set_result(True)
    await call
    assert seen == [("task_status", {}, "No tasks are queued or running.")]
    tools.hold = asyncio.get_running_loop().create_future()
    tools.hold.set_result(False)
    skipped = await status.handler({})
    assert "stays undone" in text_of(skipped)
    assert len(seen) == 1


async def test_a_call_logs_the_text_its_tool_returned(tasks, context, memory, embedder):
    async def refuse(args: dict) -> dict:
        return text("No turn of this conversation carried Guest 5")

    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: None,
        task_tools=make_task_tools(tasks, memory.turns),
        extra=[tool("refuse", "Refuses.", {"type": "object", "properties": {}})(refuse)],
    )
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}")
    try:
        await by_name(tools, "refuse").handler({})
    finally:
        logger.remove(sink)

    assert any(
        "Tool refuse returned: No turn of this conversation carried Guest 5" in line
        for line in lines
    )


async def test_a_raising_tool_is_logged_and_answers_that_it_failed(
    tasks, context, memory, embedder
):
    async def boom(args: dict) -> dict:
        raise ValueError("boom")

    seen = []
    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: seen.append(name),
        task_tools=make_task_tools(tasks, memory.turns),
        extra=[tool("boom", "Raises.", {"type": "object", "properties": {}})(boom)],
    )
    lines: list[str] = []
    sink = logger.add(lines.append, format="{level} {message}")
    try:
        reply = await by_name(tools, "boom").handler({})
    finally:
        logger.remove(sink)

    assert text_of(reply) == "The tool failed: boom"
    assert any("ERROR Tool boom raised with {}" in line for line in lines)
    assert any("Tool boom returned: The tool failed: boom" in line for line in lines)
    assert seen == []


async def remember_place(args: dict) -> dict:
    return {"content": [{"type": "text", "text": f"Remembered {args['path']}."}]}


async def test_extra_tools_are_served_and_wait_for_the_hold(
    tasks, context, memory, embedder
):
    seen = []
    extra = tool(
        "remember_place",
        "Remembers where something is.",
        {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    )(remember_place)
    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: seen.append((name, result)),
        task_tools=make_task_tools(tasks, memory.turns),
        extra=[extra],
    )
    assert tools.names[-1] == "remember_place"
    hold = asyncio.get_running_loop().create_future()
    tools.hold = hold
    call = asyncio.create_task(by_name(tools, "remember_place").handler({"path": "/notes"}))
    await drain()
    assert not call.done() and seen == []
    hold.set_result(False)
    skipped = await call
    assert "stays undone" in text_of(skipped) and seen == []
    hold = asyncio.get_running_loop().create_future()
    hold.set_result(True)
    tools.hold = hold
    result = await by_name(tools, "remember_place").handler({"path": "/notes"})
    assert text_of(result) == "Remembered /notes."
    assert seen == [("remember_place", "Remembered /notes.")]


async def test_introduce_and_forget_person_reach_people(
    tasks, context, memory, embedder
):
    people = FakePeople([ALEX])
    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: None,
        task_tools=make_task_tools(tasks, memory.turns),
        people=people,
    )
    assert tools.names[-4:] == ["introduce", "correct_speaker", "forget_voice", "forget_person"]
    introduced = await by_name(tools, "introduce").handler({"label": "Guest 1", "name": "Varga"})
    assert text_of(introduced) == (
        "You know Varga from now on. "
        "You already said so; the reply ends here unless more was asked."
    )
    await by_name(tools, "introduce").handler({"name": "Z"})
    assert people.introduced == [("Varga", "Guest 1"), ("Z", None)]
    forgotten = await by_name(tools, "forget_person").handler({"name": "Alex"})
    assert text_of(forgotten) == (
        "Alex and their voice are forgotten. "
        "You already said so; the reply ends here unless more was asked."
    )
    unknown = await by_name(tools, "forget_person").handler({"name": "Sam"})
    assert text_of(unknown) == "You know nobody named Sam."


async def test_forget_voice_runs_on_the_owners_own_turn_alone(tasks, context, memory, embedder):
    people = FakePeople([ALEX])
    origin = ["T-typed"]
    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", origin[0]),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: None,
        task_tools=make_task_tools(tasks, memory.turns),
        people=people,
    )
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(
        turn("T-typed", "C-1", 1_000.0, "Clear my voice.", speaker="user", channel="text")
    )
    await memory.turns.append(
        turn("T-heard", "C-1", 1_010.0, "Clear Alex's voice.", speaker="user", utterance_id="U-9")
    )
    forget = by_name(tools, "forget_voice")
    cleared = await forget.handler({"name": "Alex"})
    assert text_of(cleared).startswith("Alex's voice is cleared")
    origin[0] = "T-heard"
    refused = await forget.handler({"name": "Alex"})
    assert text_of(refused).startswith("Clearing a voice follows the owner's own request")
    assert people.voices_forgotten == ["Alex"]


class CorrectingPeople(FakePeople):
    """`FakePeople` that records each speaker correction and knows the roster's names."""

    def __init__(self, roster: list[Person]):
        super().__init__(roster)
        self.corrected: list[tuple[str, list[str]]] = []

    async def correct_speaker(self, said_by: str | None, turns: list[TurnRecord]) -> int | None:
        """Records the name and the turn ids, and returns 1 for a name in the roster or None."""
        self.corrected.append((said_by, [turn.turn_id for turn in turns]))
        if said_by is None:
            return 1
        return 1 if any(person.name == said_by for person in self.roster) else None


def heard_as(display: str) -> SpeakerLabel:
    return SpeakerLabel(
        segment_id=f"S-{display}",
        start_ts=0.0,
        end_ts=1.0,
        person_id=None,
        display=display,
        band="known",
        score=0.6,
    )


async def test_correct_speaker_records_this_the_previous_or_every_turn_of_a_label(
    tasks, context, memory, embedder
):
    people = CorrectingPeople([ALEX])
    people.by_utterance = {"U-2": [heard_as("Guest 3")], "U-4": [heard_as("Guest 3")]}
    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: None,
        task_tools=make_task_tools(tasks, memory.turns),
        people=people,
    )
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(
        turn("T-1", "C-1", 990.0, "Do you dance?", speaker="user", utterance_id="U-1")
    )
    await memory.turns.append(
        turn("T-2", "C-1", 1_000.0, "Only on weekends.", speaker="user", utterance_id="U-2")
    )
    await memory.turns.append(turn("T-3", "C-1", 1_005.0, "Salsa is fun.", speaker="assistant"))
    await memory.turns.append(
        turn("T-4", "C-1", 1_010.0, "That was me.", speaker="user", utterance_id="U-4")
    )
    correct = by_name(tools, "correct_speaker")
    assert correct.input_schema["required"] == ["turn"]
    this = await correct.handler({"said_by": "Alex", "turn": "this"})
    assert text_of(this) == (
        "Recorded: Alex spoke that turn. "
        "You already said so; the reply ends here unless more was asked."
    )
    await correct.handler({"said_by": "Alex", "turn": "previous"})
    unknown = await correct.handler({"said_by": "Angela", "turn": "previous"})
    assert text_of(unknown) == (
        "You know nobody named Angela yet. Call introduce with name Angela alone, then "
        "correct_speaker again."
    )
    await correct.handler({"said_by": "Alex", "turn": "previous", "count": 5})
    every = await correct.handler(
        {"said_by": "Alex", "turn": "every_turn_of", "heard_as": "guest 3"}
    )
    assert text_of(every) == (
        "Recorded: Alex spoke those 2 turns. "
        "You already said so; the reply ends here unless more was asked."
    )
    absent = await correct.handler(
        {"said_by": "Alex", "turn": "every_turn_of", "heard_as": "Guest 7"}
    )
    assert text_of(absent) == "No turn of this conversation carried Guest 7."
    named = await correct.handler(
        {"said_by": "Angela", "turn": "every_turn_of", "heard_as": "alex"}
    )
    assert text_of(named) == "Name the turns with previous and count."
    guest = await correct.handler({"turn": "previous"})
    assert text_of(guest) == (
        "Recorded: a guest you have no name for spoke that turn. "
        "You already said so; the reply ends here unless more was asked."
    )
    assert people.corrected == [
        ("Alex", ["T-4"]),
        ("Alex", ["T-2"]),
        ("Angela", ["T-2"]),
        ("Alex", ["T-1", "T-2"]),
        ("Alex", ["T-2", "T-4"]),
        (None, ["T-2"]),
    ]


async def test_look_returns_jpeg_frames_oldest_first(tools: JarvisTools, frames: FakeFrames):
    result = await by_name(tools, "look").handler({"n": 2})
    caption, *images = result["content"]
    assert frames.requests == [2]
    assert caption["text"].startswith("2 camera frames, oldest first, taken ")
    assert [image["mimeType"] for image in images] == ["image/jpeg", "image/jpeg"]
    decoded = [
        cv2.imdecode(np.frombuffer(base64.b64decode(image["data"]), np.uint8), cv2.IMREAD_COLOR)
        for image in images
    ]
    assert all(image.shape == (48, 64, 3) for image in decoded)
    assert decoded[0][..., 2].mean() > 200
    assert decoded[1][..., 0].mean() > 200


async def test_remember_off_the_record_writes_no_note(
    tasks, context, memory, embedder, monkeypatch
):
    tools = JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        embedder,
        None,
        lambda: "responder-7",
        lambda name, args, result: None,
        task_tools=make_task_tools(tasks, memory.turns),
        off_record=lambda: True,
    )
    applied = []
    apply = memory.memories.apply

    async def recording(ops, author, run_id, vectors=None):
        applied.append(ops)
        return await apply(ops, author, run_id, vectors)

    monkeypatch.setattr(memory.memories, "apply", recording)
    result = await by_name(tools, "remember").handler({"about": "other"})
    assert "off the record" in text_of(result)
    assert applied == []


