import math
import re
import time

from jarvis.brain.context_assembler import GIST_HEADER, ContextAssembler
from jarvis.config import JarvisConfig
from jarvis.contracts import TaskRequest, TurnRecord
from jarvis.memory import MemoryStore
from jarvis.memory.retriever import RECALL_HEADER
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from tests.brain.fakes import HUMAN_STATE, FakeFaces, FakeLexicon, FakeTasks
from tests.contracts.samples import SPEECH_PROPOSAL, TASK_REQUEST, WORKER_TASK_RECORD
from tests.fakes.fake_embedder import FakeEmbedder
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
) -> ContextAssembler:
    if budget_tokens is not None:
        responder = config.responder.model_copy(update={"context_budget_tokens": budget_tokens})
        config = config.model_copy(update={"responder": responder})
    memory_config = config.memory.model_copy(update={"past_min_cosine": floor})
    config = config.model_copy(update={"memory": memory_config})
    paths = config.paths
    return ContextAssembler(
        Personality(config, memory),
        memory.retriever,
        memory.embedder,
        memory.memories,
        memory.turns,
        tasks,
        memory.tasks,
        faces,
        memory.proposals,
        lexicon,
        PromptLibrary(paths.config_dir / "prompts", paths.data_dir / "run", config.owner.name),
        config,
    )


async def answer(context: ContextAssembler, current: TurnRecord, exclude: set[str]):
    return await context.for_turn(
        current.conversation_id, current.text, current.channel, current.t_start, exclude
    )


def tags(text: str) -> list[str]:
    return re.findall(r"^\[(\w+)\]", text, flags=re.MULTILINE)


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
    [principle] = await memory.memories.apply(
        [rule("Open the page before quoting it.", scope_tags=("wiki_fact",))], "lessons", "S-2"
    )
    await memory.personality.upsert_traits(
        [
            trait(
                "TR-7",
                "taste_ideas",
                "I like one assumption that explains a lot.",
                0.6,
                scope_tags=("wiki_fact",),
            )
        ]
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
    assert context.text.startswith(
        "<jarvis-context>\n[spoken] What you said aloud, as the voice spoke it:"
    )
    assert context.text.endswith("\n</jarvis-context>")
    assert tags(context.text) == [
        "spoken",
        "time",
        "perception",
        "tasks",
        "finished",
        "delivered",
        "note",
        "memories",
        "gists",
        "principles",
        "character",
    ]
    assert "[perception] Denis is typing and looking at the screen." in context.text
    assert "[tasks] K-1 | queued | " in context.text
    assert (
        "[finished] finished 9 min ago, answer delivered: "
        "What does the wiki say about ambiguity aversion?"
    ) in context.text
    assert "[delivered] The worker found two urns." in context.text
    assert (
        '[note] Your previous answer was interrupted; Denis heard: "The worker found two urns."'
        in context.text
    )
    assert f"[memories] {RECALL_HEADER}\n- {fact} | fact | " in context.text
    assert f"[gists] {GIST_HEADER}\n- {gist} | gist | Ellsberg's paradox | read " in context.text
    assert f"[principles] - {principle}: Open the page before quoting it." in context.text
    assert "[character] - TR-7: I like one assumption that explains a lot." in context.text
    assert context.injected_ids == [fact, gist, principle, "TR-7"]


async def test_tasks_read_nothing_running_and_empty_sections_are_omitted(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    current = turn("T-1", "C-1", now - 2, "How are you?", speaker="user", was_interrupted=False)
    context = await answer(assembler(config, memory, tasks), current, set())
    assert tags(context.text) == ["time", "tasks"]
    assert "[tasks] nothing running" in context.text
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
    assert block.text.index("[finished]") < block.text.index("[memories]")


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
    assert "[tasks] K-run | queued |" in block.text
    assert "finished" not in tags(block.text)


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
    assert "finished" not in tags(block.text)


async def test_session_ids_stay_out_of_the_principles(config, memory, tasks):
    [principle] = await memory.memories.apply(
        [rule("Keep it short.", scope_tags=("voice",))], "lessons", "S-1"
    )
    current = turn("T-1", "C-9", time.time(), "Hello there.", speaker="user")
    context = await answer(assembler(config, memory, tasks), current, {principle})
    assert "principles" not in tags(context.text)


async def test_memories_are_trimmed_first_at_the_budget(config, memory, tasks):
    ids = await memory.memories.apply(
        [memory_op("fact", f"Ellsberg urn fact number {i}: " + "detail " * 60) for i in range(5)],
        "sleep_agent",
        "S-1",
    )
    [principle] = await memory.memories.apply(
        [rule("Open the page before quoting it.", scope_tags=("wiki_fact",))], "lessons", "S-2"
    )
    current = turn("T-1", "C-9", time.time(), "What does the wiki say about Ellsberg urn facts?")
    full = await answer(assembler(config, memory, tasks), current, set())
    assert len([ref for ref in full.injected_ids if ref in ids]) == 5
    trimmed = await answer(assembler(config, memory, tasks, budget_tokens=300), current, set())
    kept = [ref for ref in trimmed.injected_ids if ref in ids]
    assert 0 < len(kept) < 5
    assert trimmed.injected_ids[-1] == principle
    assert len(trimmed.text) <= 4 * 300
    bare = await answer(assembler(config, memory, tasks, budget_tokens=30), current, set())
    assert tags(bare.text) == ["time", "tasks"]
    assert bare.injected_ids == []


async def test_gists_follow_memories_and_the_second_drops_before_principles(config, memory, tasks):
    query = "What does the wiki say about Knightian uncertainty?"
    gists = {
        await add_gist(memory, query, f"Knight page {page}", f"A/{page}.md", "Risk differs.")
        for page in "AB"
    }
    [principle] = await memory.memories.apply(
        [rule("Name the page you remember.", scope_tags=("wiki_fact",))], "lessons", "S-2"
    )
    current = turn("T-1", "C-9", time.time(), query, speaker="user")
    full = await answer(assembler(config, memory, tasks), current, set())
    assert tags(full.text)[-2:] == ["gists", "principles"]
    assert set(full.injected_ids) == gists | {principle}
    line = next(line for line in full.text.splitlines() if " | gist | " in line)
    budget = math.ceil((len(full.text) - len(line) - 1) / 4)
    trimmed = await answer(assembler(config, memory, tasks, budget_tokens=budget), current, set())
    assert len(trimmed.injected_ids) == 2
    assert trimmed.injected_ids[0] in gists and trimmed.injected_ids[1] == principle
    assert tags(trimmed.text)[-2:] == ["gists", "principles"]


async def test_character_holds_two_scoped_traits_and_refreshes_on_the_eighth_turn(
    config, memory, tasks
):
    now = time.time()
    await memory.personality.upsert_traits(
        [
            trait("TR-a", "taste_ideas", "Small tidy proofs please me.", 0.9, scope_tags=("chat",)),
            trait("TR-b", "habit", "I ask one question at a time.", 0.8, scope_tags=("chat",)),
            trait("TR-c", "interest", "Sovereign spreads hold me.", 0.7, scope_tags=("chat",)),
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
    assert "\n- TR-s1 (seed): Calm when wrong.\n" in late.text


async def test_session_prompt_follows_the_a51_order(config, memory, tasks):
    now = time.time()
    await memory.personality.upsert_traits(
        [trait("TR-1", "character", "I am curious about mechanisms.", 0.8, stage="seed")]
    )
    [principle] = await memory.memories.apply(
        [rule("Stop when the content is done.")], "lessons", "S-1"
    )
    expired = SPEECH_PROPOSAL.model_copy(
        update={
            "instruction": "Tell Denis the Ellsberg page was revised.",
            "text": None,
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
    assert text.startswith(constitution + "\n\n# Glossary\n")
    assert "\n\n## How you think\n" in text
    assert all(f"## {title}\n{core.section(title)}" in constitution for title in CONSTITUTION)
    assert "## Temperament" not in text
    order = [
        "## How you think",
        "## Who I am now\n- TR-1 (seed): I am curious about mechanisms.\nTraits describe me; ",
        "## My body\nI think here, on this computer, at high effort.",
        "## Where I live\nThe folder I was given holds two research wikis on economic ambiguity "
        "and political risk: AmbiguityWiki, PoliticalRiskWiki.",
        f"## Your self-model\n- {principle}: Stop when the content is done.",
        "Names and terms Denis uses: Knightian, Ellsberg",
    ]
    positions = [text.index(part) for part in order]
    assert positions == sorted(positions)
    assert "Things you wanted to tell" not in text
    assert "The research is done." not in text
    assert "{owner}" not in text
    assert "## This conversation so far" not in text
    assert prompt.injected_ids == ["TR-1", principle]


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
        update={"instruction": "Tell Denis the page was revised.", "text": None, "expires_ts": 0}
    )
    await memory.proposals.record(expired, "expired")
    carried = ["Denis: " + "Ellsberg " * 3_000, "Jarvis: Two urns."]
    prompt = await assembler(config, memory, tasks).session_prompt(
        "responder-4", "Denis is comparing ambiguity models.", carried
    )
    text = prompt.path.read_text()
    assert text.endswith(
        "## This conversation so far\n"
        "You are in the middle of a conversation with Denis; the next message continues it.\n"
        "Earlier, in summary:\nDenis is comparing ambiguity models.\n"
        "Most recently, word for word:\n" + "\n".join(carried) + "\n"
    )
    assert "Things you wanted to tell" not in text


async def test_untold_results_enter_a_turn_only_by_relevance(config, memory, tasks):
    expired = SPEECH_PROPOSAL.model_copy(
        update={
            "instruction": "Tell Denis the Ellsberg page was revised.",
            "text": None,
            "expires_ts": 0,
        }
    )
    await memory.proposals.record(expired, "expired")
    context = assembler(config, memory, tasks, floor=0.68)
    now = time.time()
    greeting = turn("T-1", "C-1", now, "hi there", speaker="user")
    assert "untold" not in tags((await answer(context, greeting, set())).text)
    near = turn("T-2", "C-1", now, "Was the Ellsberg page revised, Denis?", speaker="user")
    block = (await answer(context, near, set())).text
    assert (
        "[untold] Things you wanted to tell Denis:\n- Tell Denis the Ellsberg page was revised."
        in block
    )


async def test_session_prompt_names_the_configured_owner(config, memory, tasks):
    theo = config.model_copy(
        update={"owner": config.owner.model_copy(update={"name": "Theo"})}
    )
    await memory.personality.upsert_traits([trait("TR-1", "habit", "I keep it short.", 0.6)])
    prompt = await assembler(theo, memory, tasks).session_prompt("responder-3", None, [])
    text = prompt.path.read_text()
    assert "Theo" in text
    assert "Theo's principles below describe what Theo wants and come first." in text
    assert "Denis" not in text.split("## How you think", 1)[1]


async def test_task_context_carries_contract_voice_principles_time_and_conversation(
    config, memory, tasks
):
    now = time.time()
    await memory.conversations.open("C-1", now - 900)
    for i in range(8):
        await memory.turns.append(turn(f"T-{i}", "C-1", now - 800 + i, f"Turn number {i}."))
    [principle] = await memory.memories.apply(
        [rule("Open the page before quoting it.", scope_tags=("wiki_fact",))], "lessons", "S-1"
    )
    [fact] = await memory.memories.apply(
        [memory_op("fact", "The Ellsberg page lists two urns.")], "sleep_agent", "S-2"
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
    )
    task = await assembler(config, memory, tasks).for_task(request)
    system = task.system_prompt_path.read_text()
    assert task.system_prompt_path == config.paths.data_dir / "run" / "worker" / "K-7.md"
    order = [
        "Answer as JSON.",
        "## Voice\nShort sentences",
        "no praise of the question.\n- TR-w1: I like plain verbs.\n- TR-w2: I cut hedges.\n\n",
        f"- {principle}:",
        "## Time\nNow: ",
    ]
    positions = [system.index(part) for part in order]
    assert positions == sorted(positions)
    assert "TR-w3" not in system and "TR-c" not in system
    assert task.prompt.startswith("Question: How many urns does the Ellsberg page list?")
    assert "Recent conversation:\nJarvis: Turn number 2." in task.prompt
    assert "Turn number 1." not in task.prompt
    assert f"{RECALL_HEADER}\n- {fact} | fact | " in task.prompt
    assert task.injected_ids == [principle, "TR-w1", "TR-w2", fact]


async def test_recall_deep_renders_items_and_reports_none(config, memory, tasks):
    context = assembler(config, memory, tasks)
    assert await context.recall_deep("Ellsberg", None, None) == (
        "No saved memories or past turns match."
    )
    [fact] = await memory.memories.apply(
        [memory_op("fact", "Ellsberg used two urns.")], "sleep_agent", "S-1"
    )
    block = await context.recall_deep("Ellsberg urns", "2026-01-01", None)
    assert block.startswith(f"{RECALL_HEADER}\n- {fact} | fact | 0 s ago | confidence 0.70 | ")
    assert await context.recall_deep("Ellsberg urns", None, "2026-01-01") == (
        "No saved memories or past turns match."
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
    assert "finished" not in tags(block.text)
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


BANNED = re.compile(
    r"\b(narrator|mouth|haiku|opus|sonnet|bridge|floor line|opener|voice model)\b",
    re.IGNORECASE,
)
RECORD = "What you said aloud, as the voice spoke it: "
CORRECTION = "If the voice changed your meaning, say so and correct it in your reply."


def with_voice(config: JarvisConfig, **updates) -> JarvisConfig:
    """Returns `config` with its voice section updated."""
    return config.model_copy(update={"voice": config.voice.model_copy(update=updates)})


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
    assert block.text.startswith(f"<jarvis-context>\n[spoken] {RECORD}")
    assert (
        f"[spoken] {RECORD}Right, two urns. Hm, whether the kink carries it. "
        "The urn holds more. Then the owner said: And then? " + CORRECTION in block.text
    )


async def test_a_barge_in_records_only_the_fraction_the_voice_played(config, memory, tasks):
    now = time.time()
    current = await previous_turn(memory, now, "The urn holds", bridge_text="Right,")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert "Right, The urn holds Then the owner said" in block.text
    assert "a wide margin" not in block.text


async def test_a_rejected_aside_is_left_out_of_the_record(config, memory, tasks):
    now = time.time()
    current = await previous_turn(memory, now, "The urn holds more.", bridge_text="Right,")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert "whether the kink carries it" not in block.text
    assert "Right, The urn holds more. Then the owner said" in block.text


async def test_a_social_turn_is_recorded_as_the_voice_spoke_it(config, memory, tasks):
    now = time.time()
    current = await previous_turn(memory, now, "Hello, Denis.")
    block = await answer(assembler(config, memory, tasks), current, set())
    assert f"{RECORD}Hello, Denis. Then the owner said" in block.text


async def test_a_connection_line_is_recorded_as_spoken(config, memory, tasks):
    now = time.time()
    current = await previous_turn(
        memory, now, "The urn holds more. The connection dropped, Denis."
    )
    block = await answer(assembler(config, memory, tasks), current, set())
    assert "The connection dropped, Denis. Then the owner said" in block.text


async def test_the_first_turn_has_no_spoken_record(config, memory, tasks):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    current = turn("T-1", "C-1", now - 5, "How are you?", speaker="user")
    await memory.turns.append(current)
    block = await answer(assembler(config, memory, tasks), current, set())
    assert "spoken" not in tags(block.text)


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
    assert (
        f"{RECORD}First old sentence. Second old sentence. Third new sentence. "
        "Then the owner said" in block.text
    )


async def test_the_spoken_record_flag_turns_the_record_off(config, memory, tasks):
    now = time.time()
    current = await previous_turn(memory, now, "The urn holds more.")
    off = with_voice(config, spoken_record_enabled=False)
    block = await answer(assembler(off, memory, tasks), current, set())
    assert "spoken" not in tags(block.text)


async def test_no_rendered_turn_context_uses_a_banned_term(config, memory, tasks):
    now = time.time()
    current = await seed_conversation(memory, now)
    block = await answer(assembler(config, memory, tasks), current, set())
    assert BANNED.findall(block.text) == []
