import math
import re
import time

from jarvis.brain import context_assembler
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Heard,
    HeardRun,
    IdentityBand,
    Injection,
    RecalledItem,
    SignalLine,
    SignalTag,
    TaskRequest,
    Thought,
    TurnRecord,
)
from jarvis.memory import MemoryStore
from jarvis.memory.retriever import RECALL_HEADER
from jarvis.people.owner_name import OwnerName
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sleep.core_pass import CorePass
from tests.brain.fakes import HUMAN_STATE, FakeFaces, FakeLexicon, FakeTasks
from tests.contracts.samples import SPEECH_PROPOSAL, TASK_REQUEST, WORKER_TASK_RECORD
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.personality.samples import memory as memory_op
from tests.personality.samples import rule, trait

CONSTITUTION = ["What I am", "Commitments", "Voice", "Boundaries", "How I grow"]


def assembler(
    config: JarvisConfig,
    memory: MemoryStore,
    tasks: FakeTasks,
    faces: FakeFaces | None = None,
    budget_tokens: int | None = None,
    lexicon: FakeLexicon | None = None,
    floor: float = 0.0,
    named: OwnerName | None = None,
    listening: object | None = None,
    thoughts: object | None = None,
    places: object | None = None,
    day: object | None = None,
    waiting: object | None = None,
    retriever: object | None = None,
    present: object | None = None,
) -> ContextAssembler:
    named = owner() if named is None else named
    if budget_tokens is not None:
        responder = config.responder.model_copy(update={"context_budget_tokens": budget_tokens})
        config = config.model_copy(update={"responder": responder})
    memory_config = config.memory.model_copy(update={"past_min_cosine": floor})
    config = config.model_copy(update={"memory": memory_config})
    paths = config.paths
    return ContextAssembler(
        Personality(config, memory, named),
        memory.retriever if retriever is None else retriever,
        memory.embedder,
        memory.memories,
        memory.turns,
        tasks,
        memory.tasks,
        faces,
        memory.proposals,
        lexicon,
        PromptLibrary(paths.config_dir / "prompts", paths.data_dir / "run", named),
        memory.persons,
        named,
        config,
        listening,
        thoughts,
        places=places,
        day=day,
        waiting=waiting,
        present=dict if present is None else present,
    )


class FakeThoughts:
    """`ThoughtPort` stand-in holding fixed thoughts and recording each `take`."""

    def __init__(self, *thoughts: Thought):
        self.thoughts = list(thoughts)
        self.taken: list[str] = []

    def take(self, conversation_id: str) -> list[Thought]:
        """Records the conversation and returns the thoughts."""
        self.taken.append(conversation_id)
        return self.thoughts

    def take_second(self, thought_id: str) -> Thought | None:
        """Returns no thought."""
        return None


def thought(thought_id: str, level: str, text: str, grounds: str | None = None) -> Thought:
    return Thought(
        thought_id=thought_id,
        conversation_id="C-1",
        level=level,
        text=text,
        grounds=grounds,
        as_of_turn_id="T-0",
        fate="queued",
        created_ts=1.0,
    )


async def answer(context: ContextAssembler, current: TurnRecord, exclude: set[str]):
    return await context.for_turn(
        current.conversation_id, current.text, current.channel, current.t_start, exclude
    )


def tags(text: str) -> list[str]:
    return re.findall(r"^\[([^\]]+)\]: ", text, flags=re.MULTILINE)


async def add_gist(memory: MemoryStore, query: str, title: str, page: str, text: str) -> str:
    vectors = await FakeEmbedder().documents([query])
    [gist_id] = await memory.memories.apply(
        [memory_op("gist", text, title=title, page=page, level="work")],
        "sleep_agent",
        "S-g",
        vectors=vectors,
    )
    return gist_id


async def seed_conversation(memory: MemoryStore, now: float):
    await memory.conversations.open("C-1", now - 600)
    await memory.turns.append(
        turn("T-1", "C-1", now - 500, "Tell me about Ellsberg.", speaker="user")
    )
    await memory.turns.append(
        turn("T-2", "C-1", now - 490, "It is about urns.", was_interrupted=False)
    )
    await memory.turns.append(
        turn(
            "T-3",
            "C-1",
            now - 100,
            "The worker found two urns.",
            end_of_turn_mode="proactive",
            was_interrupted=True,
        )
    )
    current = turn("T-4", "C-1", now - 5, "What does the wiki say about Ellsberg urns?")
    current = current.model_copy(update={"speaker": "user", "was_interrupted": False})
    await memory.turns.append(current)
    return current


async def test_turn_context_emits_every_section_in_order(config, memory, tasks):
    now = time.time()
    current = await seed_conversation(memory, now)
    [fact] = await memory.memories.apply(
        [memory_op("fact", "Ellsberg used two urns in the experiment.")], "sleep_agent", "S-1"
    )
    gist = await add_gist(
        memory, current.text, "Ellsberg's paradox", "AmbiguityWiki/ellsberg.md", "Two urns."
    )
    await memory.personality.upsert_traits(
        [trait("TR-7", "taste_ideas", "What does the wiki say about Ellsberg urns and why.", 0.6)]
    )
    await tasks.submit(TASK_REQUEST)
    await memory.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={
                "task_id": "K-9",
                "status": "done",
                "finished_ts": now - 540,
                "conversation_id": "C-1",
            }
        )
    )
    context = await answer(assembler(config, memory, tasks, FakeFaces(HUMAN_STATE)), current, set())
    assert context.text.startswith("[Said aloud]: Right, It is about urns.\n")
    assert tags(context.text) == [
        "Said aloud",
        "Said aloud",
        "Context",
        "Context",
        "Task",
        "Task",
        "Task",
        "Context",
        "Memory",
        "Memory",
        "Style",
    ]
    assert "[Context]: Denis is typing and looking at the screen." in context.text
    assert "[Task]: K-1 | queued | " in context.text
    assert (
        "[Task]: finished 9 min ago, answer delivered: "
        "What does the wiki say about ambiguity aversion?"
    ) in context.text
    assert "[Task]: delivered: The worker found two urns." in context.text
    assert (
        '[Context]: Your previous answer was interrupted; what was heard: "The worker found '
        'two urns."' in context.text
    )
    assert f"[Memory]: {fact} | fact | " in context.text
    assert f"[Memory]: {gist} | gist | Ellsberg's paradox | read " in context.text
    assert "principle |" not in context.text
    assert "[Style]: TR-7: What does the wiki say about Ellsberg urns and why." in context.text
    assert context.injected_ids == [fact, gist, "TR-7"]


async def test_queued_thoughts_enter_the_turn_as_second_and_merged_background_lines(
    config, memory, tasks
):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    current = turn("T-1", "C-1", now - 2, "How are you?", speaker="user", was_interrupted=False)
    thoughts = FakeThoughts(
        thought("R-1", "background", "Smith wrote it."),
        thought("R-2", "second", "on your line 'from 2021': it is from 2019.", "the wiki, line 3"),
        thought("R-3", "background", "The data is annual."),
    )
    context = await answer(assembler(config, memory, tasks, thoughts=thoughts), current, set())
    assert thoughts.taken == ["C-1"]
    assert (
        "[Second thought]: on your line 'from 2021': it is from 2019 (from the wiki, line 3).\n"
        in context.text
    )
    assert "[Background thought]: Smith wrote it. The data is annual." in context.text
    assert tags(context.text).count("Background thought") == 1
    assert context.injected_ids[-3:] == ["R-1", "R-2", "R-3"]
    assert [thought.thought_id for thought in context.thoughts] == ["R-1", "R-2", "R-3"]


async def test_a_turn_lists_only_the_tasks_system_one_started(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    quick = TASK_REQUEST.model_copy(update={"task_id": "K-1"})
    other = TASK_REQUEST.model_copy(update={"task_id": "K-2", "started_by": "reflection"})
    await tasks.submit(quick)
    await tasks.submit(other)
    current = turn("T-1", "C-1", now - 2, "How are you?", speaker="user", was_interrupted=False)
    context = await answer(assembler(config, memory, tasks), current, set())
    assert "K-1 | queued" in context.text and "K-2" not in context.text


async def test_a_held_result_shows_as_held_until_the_owner_asks(config, memory, tasks):
    now = time.time()
    await memory.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={
                "task_id": "K-7",
                "conversation_id": "C-old",
                "question": "Where is the report?",
                "status": "done",
                "finished_ts": now - 60,
                "held": True,
            }
        )
    )
    current = turn("T-1", "C-1", now - 2, "How are you?", speaker="user")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert "[Task]: K-7 finished, held until Denis asks: Where is the report?" in block.text


async def test_a_held_result_shows_once_as_held(config, memory, tasks):
    now = time.time()
    await memory.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={
                "task_id": "K-7",
                "conversation_id": "C-1",
                "question": "Where is the report?",
                "status": "done",
                "finished_ts": now - 60,
                "held": True,
            }
        )
    )
    current = turn("T-1", "C-1", now - 2, "How are you?", speaker="user")
    block = await answer(assembler(config, memory, tasks), current, set())
    lines = [line for line in block.text.splitlines() if "K-7" in line]
    assert lines == ["[Task]: K-7 finished, held until Denis asks: Where is the report?"]
    assert "answer delivered" not in block.text


async def test_tasks_read_nothing_running_and_empty_sections_are_omitted(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    current = turn("T-1", "C-1", now - 2, "How are you?", speaker="user", was_interrupted=False)
    context = await answer(assembler(config, memory, tasks), current, set())
    assert tags(context.text) == ["Context", "Task"]
    assert "[Task]: nothing running" in context.text
    assert context.injected_ids == []


async def test_an_old_episode_saying_still_open_renders_its_finished_tasks_live(
    config, memory, tasks
):
    now = time.time()
    [episode] = await memory.memories.apply(
        [
            memory_op(
                "episode",
                "Two research tasks are still open.",
                conversation_id="C-old",
                t_start=now - 9_000.0,
                t_end=now - 8_000.0,
                task_ids=["K-done", "K-cancelled"],
            )
        ],
        "sleep_agent",
        "S-1",
    )
    await memory.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={
                "task_id": "K-done",
                "conversation_id": "C-old",
                "question": "How do the two ambiguity models differ?",
                "status": "done",
                "created_ts": now - 9_500.0,
                "started_ts": now - 9_400.0,
                "finished_ts": now - 7_000.0,
            }
        )
    )
    await memory.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={
                "task_id": "K-cancelled",
                "conversation_id": "C-old",
                "question": "Can ambiguity aversion explain the premium?",
                "status": "cancelled",
                "created_ts": now - 9_600.0,
                "started_ts": now - 9_500.0,
                "finished_ts": now - 7_500.0,
            }
        )
    )
    current = turn(
        "T-1", "C-new", now - 5.0, "How do the two ambiguity models differ?", speaker="user"
    )
    block = await answer(assembler(config, memory, tasks), current, set())
    assert episode in block.injected_ids
    assert "still open" in block.text
    assert "answer delivered: How do the two ambiguity models differ?" in block.text
    assert "cancelled: Can ambiguity aversion explain the premium?" in block.text
    assert block.text.index("[Task]: finished") < block.text.index("[Memory]")


async def test_a_recalled_episode_of_a_running_task_renders_it_under_tasks(
    config, memory, tasks
):
    now = time.time()
    [episode] = await memory.memories.apply(
        [
            memory_op(
                "episode",
                "Jarvis started a lookup of the last train.",
                conversation_id="C-old",
                task_ids=["K-run"],
            )
        ],
        "sleep_agent",
        "S-1",
    )
    await tasks.submit(
        TASK_REQUEST.model_copy(
            update={
                "task_id": "K-run",
                "conversation_id": "C-old",
                "question": "When does the last train leave?",
                "created_ts": now - 60.0,
            }
        )
    )
    current = turn("T-1", "C-new", now, "When does the last train leave?", speaker="user")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert episode in block.injected_ids
    assert "[Task]: K-run | queued |" in block.text
    assert "[Task]: finished" not in block.text


async def test_a_recalled_episode_without_tasks_adds_no_finished_line(config, memory, tasks):
    now = time.time()
    [episode] = await memory.memories.apply(
        [memory_op("episode", "Denis asked about the weather.", conversation_id="C-old")],
        "sleep_agent",
        "S-1",
    )
    current = turn("T-1", "C-new", now, "What is the weather?", speaker="user")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert episode in block.injected_ids
    assert "[Task]: finished" not in block.text


async def test_memories_are_trimmed_first_at_the_budget(config, memory, tasks):
    ids = await memory.memories.apply(
        [memory_op("fact", f"Ellsberg urn fact number {i}: " + "detail " * 60) for i in range(5)],
        "sleep_agent",
        "S-1",
    )
    current = turn("T-1", "C-9", time.time(), "What does the wiki say about Ellsberg urn facts?")
    full = await answer(assembler(config, memory, tasks), current, set())
    assert len([ref for ref in full.injected_ids if ref in ids]) == 5
    trimmed = await answer(assembler(config, memory, tasks, budget_tokens=300), current, set())
    kept = [ref for ref in trimmed.injected_ids if ref in ids]
    assert 0 < len(kept) < 5
    assert len(trimmed.text) <= 4 * 300
    bare = await answer(assembler(config, memory, tasks, budget_tokens=30), current, set())
    assert tags(bare.text) == ["Context", "Task"]
    assert bare.injected_ids == []


async def test_the_second_gist_drops_at_the_budget(config, memory, tasks):
    query = "What does the wiki say about Knightian uncertainty?"
    gists = {
        await add_gist(memory, query, f"Knight page {page}", f"A/{page}.md", "Risk differs.")
        for page in "AB"
    }
    current = turn("T-1", "C-9", time.time(), query, speaker="user")
    full = await answer(assembler(config, memory, tasks), current, set())
    assert [line.split(" | ")[1] for line in full.text.splitlines()[-2:]] == ["gist", "gist"]
    assert set(full.injected_ids) == gists
    line = next(line for line in full.text.splitlines() if " | gist | " in line)
    budget = math.ceil((len(full.text) - len(line) - 1) / 4)
    trimmed = await answer(assembler(config, memory, tasks, budget_tokens=budget), current, set())
    assert len(trimmed.injected_ids) == 1 and trimmed.injected_ids[0] in gists
    assert " | gist | " in trimmed.text.splitlines()[-1]


async def test_held_memories_and_gists_leave_the_turn_to_the_rest(config, memory, tasks):
    query = "What does the wiki say about Knightian uncertainty?"
    gists = [
        await add_gist(memory, query, f"Knight page {page}", f"A/{page}.md", "Risk differs.")
        for page in "ABC"
    ]
    [fact] = await memory.memories.apply(
        [memory_op("fact", "Knight separated risk from uncertainty.")], "sleep_agent", "S-1"
    )
    current = turn("T-1", "C-9", time.time(), query, speaker="user")
    context = assembler(config, memory, tasks)
    first = await answer(context, current, set())
    assert fact in first.injected_ids
    second = await answer(context, current, set(first.injected_ids))
    assert fact not in second.injected_ids
    held = [ref for ref in first.injected_ids if ref in gists]
    [left] = [ref for ref in second.injected_ids if ref in gists]
    assert len(held) == 2 and left not in held


async def test_character_holds_two_close_traits_and_refreshes_on_the_eighth_turn(
    config, memory, tasks
):
    now = time.time()
    await memory.personality.upsert_traits(
        [
            trait("TR-a", "taste_ideas", "How are you today?", 0.9),
            trait("TR-b", "habit", "How are you now?", 0.8),
            trait("TR-c", "interest", "How are you really?", 0.7),
            trait("TR-s1", "character", "Calm when wrong.", 0.8, stage="seed"),
            trait("TR-s2", "character", "Curious about mechanisms.", 0.7, stage="seed"),
            trait("TR-s3", "humour_lands", "Deadpan numbers land.", 0.6),
            trait("TR-s4", "taste_writing", "Plain sentences.", 0.5),
        ]
    )
    session = {"TR-s1", "TR-s2", "TR-s3", "TR-s4"}
    await memory.conversations.open("C-1", now - 900)
    for i in range(7):
        await memory.turns.append(turn(f"T-{i}", "C-1", now - 800 + 10 * i, "Hm.", speaker="user"))
    first = turn("T-0", "C-1", now - 800, "How are you?", speaker="user")
    context = assembler(config, memory, tasks)
    early = await answer(context, first, session)
    assert early.injected_ids == ["TR-a", "TR-b"]
    eighth = turn("T-8", "C-1", now - 5, "How are you?", speaker="user")
    late = await answer(context, eighth, session)
    assert late.injected_ids == ["TR-a", "TR-b", "TR-s1", "TR-s2", "TR-s3"]
    assert "\n[Style]: TR-s1 (seed): Calm when wrong.\n" in late.text


async def test_session_prompt_follows_the_a51_order(config, memory, tasks):
    now = time.time()
    await memory.personality.upsert_traits(
        [trait("TR-1", "character", "I am curious about mechanisms.", 0.8, stage="seed")]
    )
    [principle] = await memory.memories.apply(
        [rule("Stop when the content is done.")], "lessons", "S-1"
    )
    [fact, stance] = await memory.memories.apply(
        [
            memory_op("fact", "Denis works on ambiguity.", subject="Denis's work"),
            memory_op("stance", "Ambiguity explains the premium.", topic="premium"),
        ],
        "sleep_agent",
        "S-2",
    )
    await CorePass(memory.memories, config.memory).run()
    expired = SPEECH_PROPOSAL.model_copy(
        update={
            "injection": Injection(
                kind="task", lines=["Tell Denis the Ellsberg page was revised."], source_ref="K-1"
            ),
            "expires_ts": now - 60,
        }
    )
    live = SPEECH_PROPOSAL.model_copy(
        update={"proposal_id": "Q-2", "source_ref": "K-2", "expires_ts": now + 600}
    )
    await memory.proposals.record(expired, "expired")
    await memory.proposals.record(live, "deferred")
    context = assembler(config, memory, tasks, lexicon=FakeLexicon())
    prompt = await context.session_prompt("responder-1", None, [])
    assert prompt.path == config.paths.data_dir / "run" / "responder" / "responder-1.md"
    text = prompt.path.read_text()
    core = context._personality.core
    constitution = core.sections(CONSTITUTION)
    assert text.startswith(constitution + "\n\n### Lines\n")
    assert "\n\n## How you think\n" in text
    assert "your whole reply when you choose silence" in text
    assert all(f"## {title}\n{core.section(title)}" in constitution for title in CONSTITUTION)
    assert "## Temperament" not in text
    order = [
        "## How you think",
        "## Who I am now\n- TR-1 (seed): I am curious about mechanisms.\nTraits describe me; ",
        "## My body\nI think here, on this computer, at medium effort.",
        f"## Where I live\nMy folder is {config.paths.wiki_dir}. I read anything in it myself, "
        "and my background tasks write in it where I am asked to. It holds two research wikis on "
        "economic ambiguity and political risk. The parts I read on my own are AmbiguityWiki, "
        "PoliticalRiskWiki.",
        f"[Core]: {principle}: Stop when the content is done.\n"
        f"[Core]: {fact} | fact | Denis works on ambiguity.\n\n",
        "[Index]: premium | 1 stance\n\n",
        "Names and terms Denis uses: Knightian, Ellsberg",
    ]
    positions = [text.index(part) for part in order]
    assert positions == sorted(positions)
    assert stance not in text
    assert "Things you wanted to tell" not in text
    assert "The research is done." not in text
    assert "{owner}" not in text
    assert "## This conversation so far" not in text
    assert prompt.injected_ids == ["TR-1", principle, fact]


async def test_a_new_conversation_starts_without_the_previous_one(config, memory, tasks):
    now = time.time()
    await memory.memories.apply(
        [
            memory_op(
                "episode",
                "Denis asked about the political risk premium.",
                t_end=now - 3_600,
                open_task_ids=["K-5"],
            )
        ],
        "sleep_agent",
        "S-1",
    )
    await memory.tasks.upsert(WORKER_TASK_RECORD.model_copy(update={"task_id": "K-5"}))
    prompt = await assembler(config, memory, tasks).session_prompt("responder-2", None, [])
    text = prompt.path.read_text()
    assert "political risk premium" not in text
    assert "previous conversation" not in text.lower()
    assert "K-5" not in text
    assert prompt.injected_ids == []


async def test_a_handover_prompt_ends_with_the_summary_and_the_carried_lines(
    config, memory, tasks
):
    expired = SPEECH_PROPOSAL.model_copy(
        update={
            "injection": Injection(
                kind="task", lines=["Tell Denis the page was revised."], source_ref="K-1"
            ),
            "expires_ts": 0,
        }
    )
    await memory.proposals.record(expired, "expired")
    carried = ["[Person: Denis]: " + "Ellsberg " * 3_000, "[Said aloud]: Two urns."]
    prompt = await assembler(config, memory, tasks).session_prompt(
        "responder-4", "Denis is comparing ambiguity models.", carried
    )
    text = prompt.path.read_text()
    assert text.endswith(
        "## This conversation so far\n"
        "You are in the middle of a conversation; the next message continues it.\n"
        "Earlier, in summary:\nDenis is comparing ambiguity models.\n"
        "Most recently, word for word:\n" + "\n".join(carried) + "\n"
    )
    assert "Things you wanted to tell" not in text


async def test_untold_results_enter_a_turn_only_by_relevance(config, memory, tasks):
    expired = SPEECH_PROPOSAL.model_copy(
        update={
            "injection": Injection(
                kind="task", lines=["Tell Denis the Ellsberg page was revised."], source_ref="K-1"
            ),
            "expires_ts": 0,
        }
    )
    await memory.proposals.record(expired, "expired")
    context = assembler(config, memory, tasks, floor=0.68)
    now = time.time()
    greeting = turn("T-1", "C-1", now, "hi there", speaker="user")
    assert "still to tell" not in (await answer(context, greeting, set())).text
    near = turn("T-2", "C-1", now, "Was the Ellsberg page revised, Denis?", speaker="user")
    block = (await answer(context, near, set())).text
    assert "[Task]: still to tell Denis: Tell Denis the Ellsberg page was revised." in block


async def test_an_untold_result_reaches_the_turn_whole(config, memory, tasks):
    line = "Tell Denis the Ellsberg page was revised. " + "The revision adds a note. " * 30
    long = SPEECH_PROPOSAL.model_copy(
        update={
            "injection": Injection(kind="task", lines=[line], source_ref="K-1"),
            "expires_ts": 0,
        }
    )
    await memory.proposals.record(long, "expired")
    context = assembler(config, memory, tasks, floor=0.0)
    near = turn("T-2", "C-1", time.time(), "Was the Ellsberg page revised, Denis?", speaker="user")
    assert f"still to tell Denis: {line}" in (await answer(context, near, set())).text


async def test_an_untold_line_offered_twice_shows_once(config, memory, tasks):
    injection = Injection(
        kind="task", lines=["Tell Alex the Ellsberg page was revised."], source_ref="K-1"
    )
    first = SPEECH_PROPOSAL.model_copy(
        update={"proposal_id": "Q-1", "injection": injection, "expires_ts": 0}
    )
    second = SPEECH_PROPOSAL.model_copy(
        update={"proposal_id": "Q-2", "injection": injection, "expires_ts": 0}
    )
    await memory.proposals.record(first, "expired")
    await memory.proposals.record(second, "expired")
    context = assembler(config, memory, tasks, floor=0.0)
    near = turn("T-2", "C-1", time.time(), "Was the Ellsberg page revised?", speaker="user")
    text = (await answer(context, near, set())).text
    assert text.count("still to tell") == 1


async def test_session_prompt_names_the_owner_before_and_after_the_name_is_known(
    config, memory, tasks
):
    named = owner(None)
    default_name = owner().label
    context = assembler(config, memory, tasks, named=named)
    await memory.personality.upsert_traits([trait("TR-1", "habit", "I keep it short.", 0.6)])
    before = (await context.session_prompt("responder-3", None, [])).path.read_text()
    assert "the owner's principles below describe what the owner wants and come first." in before
    assert f"{default_name}'s principles" not in before
    named.name = "Theo"
    text = (await context.session_prompt("responder-4", None, [])).path.read_text()
    assert "Theo's principles below describe what Theo wants and come first." in text
    assert f"{default_name}'s principles" not in text
    assert "the owner's principles" not in text


async def test_the_turn_says_the_owner_is_unnamed_until_the_name_is_learned(
    config, memory, tasks
):
    named = owner(None)
    context = assembler(config, memory, tasks, named=named)
    typed = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert context.speakers(typed, None, []) == [
        "[Context]: Channel: typed.",
        "[Context]: The owner's name is unknown.",
    ]
    assert context.speech(typed, None) == ["[Typed]: Hello."]
    named.name = "Denis"
    assert context.speakers(typed, None, []) == ["[Context]: Channel: typed."]
    assert context.speech(typed, None) == ["[Typed]: Hello."]


class WokenGate:
    """Listening gate whose wake flag the test sets."""

    def __init__(self):
        self.woken_by_name = False


async def test_the_turn_says_the_name_woke_jarvis_while_the_gate_reports_it(
    config, memory, tasks
):
    gate = WokenGate()
    context = assembler(config, memory, tasks, listening=gate)
    spoken = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="voice")
    assert context.speakers(spoken, None, []) == ["[Context]: Channel: spoken."]
    gate.woken_by_name = True
    assert context.speakers(spoken, None, []) == [
        "[Context]: Channel: spoken.",
        "[Context]: Your name just woke you.",
    ]


async def test_task_context_carries_the_enclave_core_index_principles_and_time(
    config, memory, tasks
):
    now = time.time()
    await memory.conversations.open("C-1", now - 900)
    for i in range(8):
        await memory.turns.append(turn(f"T-{i}", "C-1", now - 800 + i, f"Turn number {i}."))
    [principle] = await memory.memories.apply(
        [rule("Stop when the content is done.")], "lessons", "S-1"
    )
    [core_fact] = await memory.memories.apply(
        [memory_op("fact", "Maya works on ambiguity.", subject="Maya's work")],
        "sleep_agent",
        "S-2",
    )
    await CorePass(memory.memories, config.memory).run()
    [wiki_rule] = await memory.memories.apply(
        [rule("Open the page before quoting it.", scope_tags=("wiki_fact",))], "lessons", "S-3"
    )
    [fact] = await memory.memories.apply(
        [memory_op("fact", "The Ellsberg page lists two urns.", subject="Ellsberg")],
        "sleep_agent",
        "S-4",
    )
    await memory.personality.upsert_traits(
        [
            trait("TR-w1", "taste_writing", "I like plain verbs.", 0.9),
            trait("TR-w2", "taste_writing", "I cut hedges.", 0.7),
            trait("TR-w3", "taste_writing", "I like short paragraphs.", 0.5),
            trait("TR-c", "character", "Calm when wrong.", 0.95),
        ]
    )
    request = TaskRequest(
        task_id="K-7",
        conversation_id="C-1",
        origin_turn_id="T-7",
        question="How many urns does the Ellsberg page list?",
        kind="answer",
        effort="low",
        created_ts=now,
        started_by="quick",
    )
    context = assembler(config, memory, tasks)
    task = await context.for_task(request)
    system = task.system_prompt_path.read_text()
    core = context._personality.core
    assert task.system_prompt_path == config.paths.data_dir / "run" / "worker" / "K-7.md"
    assert system.startswith(core.sections(CONSTITUTION) + "\n\n")
    order = [
        "Answer as JSON.",
        "## Where I live",
        f"[Core]: {principle}: Stop when the content is done.\n"
        f"[Core]: {core_fact} | fact | Maya works on ambiguity.",
        "[Index]: Ellsberg | 1 fact",
        f"- {wiki_rule}:",
        "## Time\nNow: ",
    ]
    positions = [system.index(part) for part in order]
    assert positions == sorted(positions)
    assert "TR-w1" not in system and "TR-c" not in system
    assert f"[Memory]: {core_fact}" not in task.prompt
    assert task.prompt.startswith("[Intent]: How many urns does the Ellsberg page list?\n\n")
    assert "\n\n[Said aloud]: Turn number 2.\n[Said aloud]: Turn number 3." in task.prompt
    assert "Turn number 1." not in task.prompt
    assert f"[Context]: {RECALL_HEADER}\n[Memory]: {fact} | fact | " in task.prompt
    assert task.injected_ids == [principle, core_fact, wiki_rule, fact]
    assert task.present == {}


async def test_the_task_prompt_puts_said_first_then_question_then_done_when(
    config, memory, tasks
):
    request = TaskRequest(
        task_id="K-8",
        conversation_id=None,
        origin_turn_id="T-1",
        question="How many urns does the Ellsberg page list?",
        said="Look into the Ellsberg page and tell me about the urns.",
        done_when="the number of urns with the line it comes from",
        kind="answer",
        effort="low",
        created_ts=time.time(),
        started_by="quick",
    )
    task = await assembler(config, memory, tasks).for_task(request)
    said = task.prompt.index("[Intent]: Denis said: Look into the Ellsberg page")
    question = task.prompt.index("[Intent]: How many urns does the Ellsberg page list?")
    done_when = task.prompt.index("[Intent]: Done when: the number of urns")
    assert said < question < done_when


async def test_the_system_prompt_appends_the_kind_check_list(config, memory, tasks):
    request = TaskRequest(
        task_id="K-9",
        conversation_id=None,
        origin_turn_id="T-1",
        question="Add a test for the urn count.",
        kind="code",
        effort="medium",
        created_ts=time.time(),
        started_by="quick",
    )
    task = await assembler(config, memory, tasks).for_task(request)
    system = task.system_prompt_path.read_text()
    assert (
        system.index("Answer as JSON.")
        < system.index("## How you change code")
        < system.index("## Where I live")
    )


async def test_a_read_only_task_is_told_it_reads_only(config, memory, tasks):
    request = TaskRequest(
        task_id="K-10",
        conversation_id=None,
        origin_turn_id="T-1",
        question="What does the page say about urns?",
        kind="research",
        effort="low",
        created_ts=time.time(),
        started_by="quick",
    )
    task = await assembler(config, memory, tasks).for_task(request)
    assert (
        f"[Context]: Work in {config.paths.wiki_dir}. This task reads only." in task.prompt
    )


async def test_places_lines_join_the_brief(config, memory, tasks):
    async def places(question: str) -> list[str]:
        return ["[Context]: Place: /notes | the urn notes | used 2 d ago | 3 uses"]

    request = TaskRequest(
        task_id="K-11",
        conversation_id=None,
        origin_turn_id="T-1",
        question="What does the urn note say?",
        kind="answer",
        effort="low",
        created_ts=time.time(),
        started_by="quick",
    )
    task = await assembler(config, memory, tasks, places=places).for_task(request)
    blocks = task.prompt.split("\n\n")
    work = f"[Context]: Work in {config.paths.wiki_dir}. This task reads only."
    at = blocks.index(work)
    assert blocks[at + 1] == "[Context]: Place: /notes | the urn notes | used 2 d ago | 3 uses"


async def test_recall_deep_renders_items_and_reports_none(config, memory, tasks):
    context = assembler(config, memory, tasks)
    assert await context.recall_deep("Ellsberg", None, None) == (
        "The search of saved memories and past turns came back empty."
    )
    [fact] = await memory.memories.apply(
        [memory_op("fact", "Ellsberg used two urns.")], "sleep_agent", "S-1"
    )
    block = await context.recall_deep("Ellsberg urns", "2026-01-01", None)
    assert block.startswith(f"[Memory]: {fact} | fact | 0 s ago | confidence 0.70 | ")
    assert await context.recall_deep("Ellsberg urns", None, "2026-01-01") == (
        "The search of saved memories and past turns came back empty."
    )


GREETING = "hi there can you hear me"
TOPIC = "can we go deeper on political risk"


async def test_a_greeting_in_a_new_conversation_leaves_earlier_conversations_out(
    config, memory, tasks
):
    now = time.time()
    [episode, fact] = await memory.memories.apply(
        [
            memory_op("episode", "We went deeper on political risk."),
            memory_op("fact", "Political risk is outside the field Denis works in."),
        ],
        "sleep_agent",
        "S-1",
    )
    await memory.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={"task_id": "K-8", "status": "done", "finished_ts": now - 60,
                    "conversation_id": "C-old"}
        )
    )
    context = assembler(config, memory, tasks, floor=0.68)
    greeting = turn("T-1", "C-new", now, GREETING, speaker="user")
    block = await answer(context, greeting, set())
    assert episode not in block.injected_ids and fact not in block.injected_ids
    assert "[Task]: finished" not in block.text
    topical = turn("T-2", "C-new", now, TOPIC, speaker="user")
    block = await answer(context, topical, set())
    assert episode in block.injected_ids


async def test_the_floor_keeps_memories_from_this_conversation(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    await memory.turns.append(turn("T-0", "C-1", now - 30, "Ellsberg urns.", speaker="user"))
    [episode] = await memory.memories.apply(
        [memory_op("episode", "Denis and I spoke about the weather today.")],
        "sleep_agent",
        "S-1",
    )
    [here] = await memory.memories.apply(
        [
            memory_op("episode", "Denis and I spoke about the weather here.").model_copy(
                update={"source_turn_ids": ["T-0"]}
            )
        ],
        "sleep_agent",
        "S-2",
    )
    context = assembler(config, memory, tasks, floor=0.99)
    block = await answer(context, turn("T-1", "C-1", now, "How are you?", speaker="user"), set())
    assert here in block.injected_ids
    assert episode not in block.injected_ids


async def test_a_stance_reaches_a_turn_only_by_relevance(config, memory, tasks):
    [stance] = await memory.memories.apply(
        [memory_op("stance", "Ambiguity aversion explains part of the premium.", topic="premium")],
        "sleep_agent",
        "S-1",
    )
    context = assembler(config, memory, tasks, floor=0.68)
    prompt = (await context.session_prompt("responder-2", None, [])).path.read_text()
    assert stance not in prompt
    near = turn("T-1", "C-1", time.time(), "Ambiguity aversion explains part of the premium?")
    assert stance in (await answer(context, near, set())).injected_ids
    far = turn("T-2", "C-1", time.time(), "hi there", speaker="user")
    assert stance not in (await answer(context, far, set())).injected_ids


async def test_the_body_follows_the_config(config, memory, tasks):
    tts = config.tts.model_copy(update={"voice": "alba"})
    changed = config.model_copy(update={"tts": tts})
    text = (await assembler(changed, memory, tasks).session_prompt("r-3", None, [])).path
    body = text.read_text().split("## My body\n", 1)[1].split("\n\n", 1)[0]
    for name in ("Parakeet", "Pocket TTS voice alba"):
        assert name in body
    for name in ("Claude", "Opus", "Sonnet", "Haiku"):
        assert name not in body
    assert "stuart_bell" not in body
    assert "The camera is off." in body


async def test_a_turn_embeds_once_for_recall_and_once_for_gists(config, memory, tasks):
    now = time.time()
    current = await seed_conversation(memory, now)
    await memory.memories.apply(
        [memory_op("fact", "Ellsberg used two urns in the experiment.")], "sleep_agent", "S-1"
    )
    await add_gist(
        memory, current.text, "Ellsberg's paradox", "AmbiguityWiki/ellsberg.md", "Two urns."
    )
    context = assembler(config, memory, tasks, floor=0.0)
    calls = []
    embedder = memory.embedder
    query, documents = embedder.query, embedder.documents

    async def counted_query(text):
        calls.append("query")
        return await query(text)

    async def counted_documents(texts):
        calls.append("documents")
        return await documents(texts)

    embedder.query, embedder.documents = counted_query, counted_documents
    await answer(context, current, set())
    assert calls == ["query", "query"]


class BandRecorder:
    """Retriever stand-in recording the bands every recall call receives."""

    def __init__(self) -> None:
        self.presents: list[dict[str, IdentityBand]] = []

    async def recall(
        self, *args: object, present: dict[str, IdentityBand], **kwargs: object
    ) -> list[RecalledItem]:
        """Records the bands and returns no item."""
        self.presents.append(present)
        return []

    async def gists(
        self, *args: object, present: dict[str, IdentityBand], **kwargs: object
    ) -> list[RecalledItem]:
        """Records the bands and returns no gist."""
        self.presents.append(present)
        return []


async def test_recall_receives_the_live_bands(config, memory, tasks):
    bands = {"owner": "known"}
    recorder = BandRecorder()
    context = assembler(config, memory, tasks, retriever=recorder, present=lambda: bands)
    current = turn("T-1", "C-1", time.time(), "How are you?", speaker="user")
    await answer(context, current, set())
    assert recorder.presents == [bands, bands]


BANNED = re.compile(
    r"\b(narrator|mouth|haiku|opus|sonnet|bridge|floor line|opener|voice model)\b",
    re.IGNORECASE,
)
SAID = "[Said aloud]: "



async def previous_turn(
    memory: MemoryStore,
    now: float,
    text: str,
    bridge_text: str | None = None,
    turn_id: str = "T-a",
):
    """Stores the previous assistant turn and returns the current user turn."""
    await memory.conversations.open("C-1", now - 600)
    await memory.turns.append(
        turn(
            turn_id,
            "C-1",
            now - 20,
            text,
            speaker="assistant",
            bridge_text=bridge_text,
            was_interrupted=False,
        )
    )
    current = turn("T-b", "C-1", now - 5, "And then?", speaker="user")
    await memory.turns.append(current)
    return current


async def test_the_spoken_record_opens_the_turn_in_spoken_order(config, memory, tasks):
    now = time.time()
    current = await previous_turn(
        memory,
        now,
        "Hm, whether the kink carries it. The urn holds more.",
        bridge_text="Right, two urns.",
    )
    block = await answer(assembler(config, memory, tasks), current, set())
    assert block.text.startswith(
        f"{SAID}Right, two urns. Hm, whether the kink carries it. The urn holds more.\n"
    )


async def test_a_barge_in_records_only_the_fraction_the_voice_played(config, memory, tasks):
    now = time.time()
    current = await previous_turn(memory, now, "The urn holds", bridge_text="Right,")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert f"{SAID}Right, The urn holds\n" in block.text
    assert "a wide margin" not in block.text


async def test_a_rejected_aside_is_left_out_of_the_record(config, memory, tasks):
    now = time.time()
    current = await previous_turn(memory, now, "The urn holds more.", bridge_text="Right,")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert "whether the kink carries it" not in block.text
    assert f"{SAID}Right, The urn holds more.\n" in block.text


async def test_a_social_turn_is_recorded_as_the_voice_spoke_it(config, memory, tasks):
    now = time.time()
    current = await previous_turn(memory, now, "Hello, Denis.")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert f"{SAID}Hello, Denis.\n" in block.text


async def test_a_connection_line_is_recorded_as_spoken(config, memory, tasks):
    now = time.time()
    current = await previous_turn(
        memory, now, "The urn holds more. The connection dropped, Denis."
    )
    block = await answer(assembler(config, memory, tasks), current, set())
    assert f"{SAID}The urn holds more. The connection dropped, Denis.\n" in block.text


async def test_the_first_turn_has_no_spoken_record(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    current = turn("T-1", "C-1", now - 5, "How are you?", speaker="user")
    await memory.turns.append(current)
    block = await answer(assembler(config, memory, tasks), current, set())
    assert "Said aloud" not in tags(block.text)


async def test_the_spoken_record_aggregates_every_turn_oldest_first(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 600)
    for index, text in enumerate(
        ("First old sentence.", "Second old sentence.", "Third new sentence."), start=1
    ):
        await memory.turns.append(
            turn(
                f"T-a{index}",
                "C-1",
                now - 40 + index,
                text,
                speaker="assistant",
                bridge_text=None,
                was_interrupted=False,
            )
        )
    current = turn("T-b", "C-1", now - 5, "And then?", speaker="user")
    await memory.turns.append(current)
    block = await answer(assembler(config, memory, tasks), current, set())
    assert block.text.startswith(
        f"{SAID}First old sentence.\n{SAID}Second old sentence.\n{SAID}Third new sentence.\n"
    )


def heard(*runs: tuple[str | None, str, str, str]) -> Heard:
    return Heard(
        runs=[
            HeardRun(
                person_id=person_id, display=display, band=band, text=text, start_ts=0, end_ts=1
            )
            for person_id, display, band, text in runs
        ]
    )


async def test_the_turn_reads_one_speech_line_per_run_with_its_context(config, memory, tasks):
    context = assembler(config, memory, tasks)
    current = turn("T-1", "C-1", time.time(), "Did you call her?", speaker="user")
    runs = heard(
        ("owner", "Denis", "known", "Shall we eat?"),
        (None, "Guest 1", "unknown", "Did you call her?"),
    )
    assert context.speech(current, runs) == [
        "[Person: Denis]: Shall we eat?",
        "[Guest 1]: Did you call her?",
    ]
    assert context.speakers(current, runs, ["Denis", "Guest 1"]) == [
        "[Context]: Channel: spoken.",
        "[Context]: Present: Denis, Guest 1.",
        "[Context]: Speaker changed from Denis to Guest 1.",
        "[Context]: Identity: Denis known, Guest 1 unknown.",
    ]


async def test_a_typed_turn_reads_as_a_typed_line(config, memory, tasks):
    context = assembler(config, memory, tasks)
    typed = turn("T-1", "C-1", time.time(), "Hello there.", speaker="user")
    typed = typed.model_copy(update={"channel": "text"})
    assert context.speech(typed, None) == ["[Typed]: Hello there."]
    assert context.speakers(typed, None, []) == ["[Context]: Channel: typed."]


async def test_no_rendered_turn_context_uses_a_banned_term(config, memory, tasks):
    now = time.time()
    current = await seed_conversation(memory, now)
    block = await answer(assembler(config, memory, tasks), current, set())
    assert BANNED.findall(block.text) == []


async def test_day_lines_join_only_the_first_turn(config, memory, tasks):
    now = time.time()
    calls = []

    async def day(conversation_id: str, at: float) -> list[SignalLine]:
        calls.append((conversation_id, at))
        return [
            SignalLine(
                tag="Last time",
                label=None,
                text="the last conversation ended today 10:00 (2 h ago)",
            )
        ]

    context = assembler(config, memory, tasks, day=day)
    await memory.conversations.open("C-1", now - 60)
    first = turn("T-1", "C-1", now - 5, "How are you?", speaker="user")
    first_block = await answer(context, first, set())
    assert "[Last time]: the last conversation ended today 10:00 (2 h ago)" in first_block.text
    assert first_block.text.index("[Context]: Now:") < first_block.text.index("[Last time]:")
    await memory.turns.append(first)
    second = turn("T-2", "C-1", now - 2, "And then?", speaker="user")
    second_block = await answer(context, second, set())
    assert "[Last time]" not in second_block.text
    assert [call[0] for call in calls] == ["C-1"]


async def test_waiting_lines_join_every_turn(config, memory, tasks):
    now = time.time()
    calls = []

    async def waiting(text: str, conversation_id: str) -> list[SignalLine]:
        calls.append((text, conversation_id))
        return [SignalLine(tag="BackgroundThought", label=None, text="The data is annual.")]

    context = assembler(config, memory, tasks, waiting=waiting)
    await memory.conversations.open("C-1", now - 60)
    first = turn("T-1", "C-1", now - 5, "How are you?", speaker="user")
    assert "[Background thought]: The data is annual." in (
        await answer(context, first, set())
    ).text
    await memory.turns.append(first)
    second = turn("T-2", "C-1", now - 2, "And then?", speaker="user")
    assert "[Background thought]: The data is annual." in (
        await answer(context, second, set())
    ).text
    assert calls == [("How are you?", "C-1"), ("And then?", "C-1")]


async def test_a_typed_turn_recalls_with_the_owner_known(config, memory, tasks):
    recorder = BandRecorder()
    context = assembler(
        config, memory, tasks, retriever=recorder, present=lambda: {"G-1": "assumed"}
    )
    typed = turn("T-1", "C-1", time.time(), "How are you?", speaker="user", channel="text")
    await answer(context, typed, set())
    assert recorder.presents == [{"owner": "known"}, {"owner": "known"}]


async def test_a_task_from_a_typed_turn_recalls_with_the_owner_known(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    await memory.turns.append(
        turn("T-1", "C-1", now - 30, "How many urns?", speaker="user", channel="text")
    )
    recorder = BandRecorder()
    context = assembler(
        config, memory, tasks, retriever=recorder, present=lambda: {"G-1": "assumed"}
    )
    request = TaskRequest(
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        question="How many urns does the Ellsberg page list?",
        kind="answer",
        effort="low",
        created_ts=now,
        started_by="quick",
    )
    await context.for_task(request)
    assert recorder.presents == [{"owner": "known"}]


async def test_reflection_blocks_carry_the_learned_principles_alone(config, memory, tasks):
    [principle] = await memory.memories.apply(
        [rule("Stop when the content is done.")], "lessons", "S-1"
    )
    await memory.memories.apply(
        [memory_op("fact", "Maya works on ambiguity.", subject="Maya's work")],
        "sleep_agent",
        "S-2",
    )
    await CorePass(memory.memories, config.memory).run()
    blocks = await assembler(config, memory, tasks).reflection_blocks()
    assert blocks == [f"[Core]: {principle}: Stop when the content is done."]


async def test_a_task_context_records_the_bands_of_its_turn(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    await memory.turns.append(turn("T-1", "C-1", now - 30, "How many urns?", speaker="user"))
    context = assembler(config, memory, tasks, present=lambda: {"G-1": "assumed"})
    request = TaskRequest(
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        question="How many urns does the Ellsberg page list?",
        kind="answer",
        effort="low",
        created_ts=now,
        started_by="quick",
    )
    task = await context.for_task(request)
    assert task.present == {"G-1": "assumed"}
    await memory.turns.append(
        turn("T-2", "C-1", now - 20, "And the page?", speaker="user", channel="text")
    )
    typed = request.model_copy(update={"task_id": "K-2", "origin_turn_id": "T-2"})
    task = await context.for_task(typed)
    assert task.present == {"owner": "known"}


class DeepRecorder:
    """Retriever stand-in recording each deep recall's bands and words."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, IdentityBand] | None, str]] = []

    async def recall_deep(
        self,
        query: str,
        since: float | None,
        until: float | None,
        k: int = 20,
        *,
        present: dict[str, IdentityBand] | None = None,
        turn_text: str = "",
    ) -> list[RecalledItem]:
        """Records the call and returns no item."""
        self.calls.append((query, present, turn_text))
        return []


async def test_recall_deep_hands_the_bands_and_the_words_to_the_retriever(
    config, memory, tasks
):
    recorder = DeepRecorder()
    context = assembler(config, memory, tasks, retriever=recorder)
    assert await context.recall_deep("urns", None, None) == (
        "The search of saved memories and past turns came back empty."
    )
    assert await context.recall_deep(
        "urns", None, None, present={"owner": "known"}, turn_text="the urn page"
    ) == "The search of saved memories and past turns came back empty."
    assert recorder.calls == [
        ("urns", None, ""),
        ("urns", {"owner": "known"}, "the urn page"),
    ]


async def spoken(
    memory: MemoryStore, conversation_id: str, now: float, *lines: tuple[str, str, str | None]
) -> TurnRecord:
    """Stores one assistant turn per `(turn id, text, bridge text)` and returns a user turn."""
    await memory.conversations.open(conversation_id, now - 600)
    for index, (turn_id, text, bridge_text) in enumerate(lines):
        await memory.turns.append(
            turn(
                turn_id,
                conversation_id,
                now - 60 + index,
                text,
                speaker="assistant",
                bridge_text=bridge_text,
                was_interrupted=False,
            )
        )
    current = turn(f"{conversation_id}-u", conversation_id, now - 5, "And then?", speaker="user")
    await memory.turns.append(current)
    return current


async def test_said_aloud_lines_follow_each_earlier_assistant_turn_with_its_bridge_text(
    config, memory, tasks
):
    now = time.time()
    current = await spoken(
        memory,
        "C-1",
        now,
        ("T-a1", "The urn holds more.", "Right, two urns."),
        ("T-a2", "The second urn is ambiguous.", None),
    )
    block = await answer(assembler(config, memory, tasks), current, set())
    assert block.text.startswith(
        f"{SAID}Right, two urns. The urn holds more.\n{SAID}The second urn is ambiguous.\n"
    )
    assert tags(block.text).count("Said aloud") == 2


async def test_said_aloud_lines_of_another_conversation_start_fresh(config, memory, tasks):
    now = time.time()
    context = assembler(config, memory, tasks)
    first = await spoken(memory, "C-1", now - 1_000, ("T-a1", "The urn holds more.", None))
    assert (await answer(context, first, set())).text.startswith(f"{SAID}The urn holds more.\n")
    second = await spoken(memory, "C-2", now, ("T-b1", "The train leaves at nine.", "Hm,"))
    block = await answer(context, second, set())
    assert block.text.startswith(f"{SAID}Hm, The train leaves at nine.\n")
    assert "The urn holds more." not in block.text
    assert tags(block.text).count("Said aloud") == 1


async def test_each_said_aloud_line_is_built_once_per_conversation(
    config, memory, tasks, monkeypatch
):
    built: list[str] = []
    line = context_assembler._line

    def counted(tag: SignalTag, text: str) -> SignalLine:
        if tag == "Said aloud":
            built.append(text)
        return line(tag, text)

    monkeypatch.setattr(context_assembler, "_line", counted)
    now = time.time()
    context = assembler(config, memory, tasks)
    first = await spoken(
        memory, "C-1", now - 100, ("T-a1", "One.", None), ("T-a2", "Two.", "Hm,")
    )
    await answer(context, first, set())
    await memory.turns.append(
        turn(
            "T-a3",
            "C-1",
            now - 50,
            "Three.",
            speaker="assistant",
            bridge_text=None,
            was_interrupted=False,
        )
    )
    later = turn("T-u2", "C-1", now - 2, "And then?", speaker="user")
    block = await answer(context, later, set())
    assert block.text.startswith(f"{SAID}One.\n{SAID}Hm, Two.\n{SAID}Three.\n")
    assert built == ["One.", "Hm, Two.", "Three."]
