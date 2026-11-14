import asyncio
import base64

import cv2
import jsonschema
import numpy as np
import pytest
from claude_agent_sdk import tool

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.contracts import Person, TurnRecord
from jarvis.memory import MemoryStore
from tests.brain.fakes import FakeLexicon, FakeTasks, make_task_tools
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import turn
from tests.personality.samples import memory as memory_op
from tests.turns.fakes import FakePeople, drain

DENIS = Person(
    person_id="owner", name="Denis", guest_number=None, created_ts=1.0, last_spoken_ts=None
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


def test_tools_with_json_schemas_and_read_only_hints(tools: JarvisTools):
    assert tools.names == [
        "start_task",
        "task_result",
        "message_task",
        "cancel_task",
        "relaunch_task",
        "answer_task",
        "task_status",
        "recall_deep",
        "remember",
        "lexicon_correct",
        "look",
    ]
    for definition in tools.tools:
        assert definition.input_schema["type"] == "object"
        jsonschema.Draft202012Validator.check_schema(definition.input_schema)
    read_only = {
        definition.name
        for definition in tools.tools
        if definition.annotations is not None
        and definition.annotations.model_dump(by_alias=True)["readOnlyHint"]
    }
    assert read_only == {"task_status", "task_result", "recall_deep", "look"}


def test_look_and_lexicon_correct_are_absent_without_frames_and_lexicon(
    tasks, context, memory, embedder
):
    tools = make_tools(tasks, context, memory, embedder, None, None)
    assert tools.names == [
        "start_task",
        "task_result",
        "message_task",
        "cancel_task",
        "relaunch_task",
        "answer_task",
        "task_status",
        "recall_deep",
        "remember",
    ]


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


async def test_remember_without_a_hint_stores_none(tools, memory):
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(turn("T-4", "C-1", 1_000.0, "Keep that in mind.", speaker="user"))
    await by_name(tools, "remember").handler({"about": "other"})
    [note] = await memory.memories.by_kind(["note"])
    assert (note.text, note.attrs["hint"]) == ("Keep that in mind.", None)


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


def test_server_is_the_in_process_jarvis_server(tools: JarvisTools):
    server = tools.server()
    assert server["type"] == "sdk"
    assert server["name"] == "jarvis"


def test_the_look_schema_bounds_the_frame_count(tools: JarvisTools):
    look = by_name(tools, "look").input_schema
    jsonschema.validate({"n": 8}, look)
    for n in (0, 9):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"n": n}, look)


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


async def test_task_status_lists_running_tasks(tools: JarvisTools):
    status = by_name(tools, "task_status")
    assert text_of(await status.handler({})) == "No tasks are queued or running."
    await by_name(tools, "start_task").handler(
        {
            "said": "q",
            "question": "q",
            "done_when": "the answer",
            "effort": "low",
            "model": "sonnet",
        }
    )
    assert " | queued | " in text_of(await status.handler({}))


async def test_recall_deep_returns_the_recall_block(tools: JarvisTools, memory: MemoryStore):
    await memory.memories.apply(
        [memory_op("fact", "Ellsberg used two urns.")], "sleep_agent", "S-1"
    )
    result = await by_name(tools, "recall_deep").handler({"query": "Ellsberg urns"})
    assert text_of(result).startswith("[Memory]: ")
    assert "Ellsberg used two urns." in text_of(result)


async def test_introduce_and_forget_person_reach_people(
    tasks, context, memory, embedder
):
    people = FakePeople([DENIS])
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
    assert tools.names[-3:] == ["introduce", "correct_speaker", "forget_person"]
    introduced = await by_name(tools, "introduce").handler({"label": "Guest 1", "name": "Varga"})
    assert text_of(introduced) == (
        "Guest 1 is Varga from now on. "
        "You already said so; the reply ends here unless more was asked."
    )
    assert people.introduced == [("Guest 1", "Varga")]
    forgotten = await by_name(tools, "forget_person").handler({"name": "Denis"})
    assert text_of(forgotten) == (
        "Denis and their voice are forgotten. "
        "You already said so; the reply ends here unless more was asked."
    )
    unknown = await by_name(tools, "forget_person").handler({"name": "Sam"})
    assert text_of(unknown) == "You know nobody named Sam."


class CorrectingPeople(FakePeople):
    """`FakePeople` that records each speaker correction and knows the roster's names."""

    def __init__(self, roster: list[Person]):
        super().__init__(roster)
        self.corrected: list[tuple[str, str]] = []

    async def correct_speaker(self, said_by: str, turn: TurnRecord) -> int | None:
        """Records the name and the turn id, and returns 1 for a name in the roster."""
        self.corrected.append((said_by, turn.turn_id))
        return 1 if any(person.name == said_by for person in self.roster) else None


async def test_correct_speaker_records_this_or_the_previous_spoken_turn(
    tasks, context, memory, embedder
):
    people = CorrectingPeople([DENIS])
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
    await memory.turns.append(turn("T-2", "C-1", 1_000.0, "Only on weekends.", speaker="user"))
    await memory.turns.append(turn("T-3", "C-1", 1_005.0, "Salsa is fun.", speaker="assistant"))
    await memory.turns.append(turn("T-4", "C-1", 1_010.0, "That was me.", speaker="user"))
    correct = by_name(tools, "correct_speaker")
    assert correct.input_schema["required"] == ["said_by", "turn"]
    this = await correct.handler({"said_by": "Denis", "turn": "this"})
    assert text_of(this) == (
        "Recorded: Denis spoke that turn. "
        "You already said so; the reply ends here unless more was asked."
    )
    await correct.handler({"said_by": "Denis", "turn": "previous"})
    unknown = await correct.handler({"said_by": "Angela", "turn": "previous"})
    assert text_of(unknown) == "You know nobody named Angela; introduce them first."
    assert people.corrected == [("Denis", "T-4"), ("Denis", "T-2"), ("Angela", "T-2")]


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


async def test_look_with_no_frame_yet_says_so(tasks, context, memory, embedder):
    tools = make_tools(tasks, context, memory, embedder, FakeFrames([]), None)
    result = await by_name(tools, "look").handler({"n": 3})
    assert result == {"content": [{"type": "text", "text": "No camera frames are available."}]}


class MuteListening:
    """Listening gate the mute tool arms; it records the requested mutes."""

    muted = False
    woken_by_name = False

    def request_mute(self, reason: str) -> None:
        """Records the requested reason."""
        self.reason = reason

    def set_owner_muted(self, muted: bool) -> None:
        """Records the owner's switch."""
        self.muted = muted


def test_the_mute_description_is_the_stepping_back_rule(
    tasks, context, memory, embedder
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
        listening=MuteListening(),
        task_tools=make_task_tools(tasks, memory.turns),
    )
    assert by_name(tools, "mute").description == (
        "Stops you listening at the end of this reply. Call it with the reply <|nothing|> "
        "when the speech in front of you belongs elsewhere: dictation to another program, a "
        "call, people talking among themselves, a text read aloud. Call it after a few words "
        "when someone asks you to stop listening. Your name followed by a comma brings you back."
    )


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


async def test_remember_on_the_record_writes_the_note(tasks, context, memory, embedder):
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
        off_record=lambda: False,
    )
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(
        turn("T-4", "C-1", 1_000.0, "Keep my extension in mind.", speaker="user")
    )
    result = await by_name(tools, "remember").handler({"about": "preference"})
    assert text_of(result) == (
        "Saved. You already said so; the reply ends here unless more was asked."
    )
    [note] = await memory.memories.by_kind(["note"])
    assert note.text == "Keep my extension in mind."


