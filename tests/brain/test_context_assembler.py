import re
import time
from pathlib import Path

import pytest

from jarvis.brain import context_assembler
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.config import JarvisConfig
from jarvis.contracts import Heard, HeardRun, TurnRecord
from jarvis.memory import MemoryStore
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.memory.thread_folder import ThreadFolder
from jarvis.personality import Personality
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.preset import default_preferences_path
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import StandingSections
from tests.fakes.owner import owner
from tests.memory.samples import turn

SAID = "[Said aloud]: "


@pytest.fixture(autouse=True)
def no_bundled_skills(monkeypatch, tmp_path):
    monkeypatch.setattr(context_assembler, "BUNDLED_PLUGIN", tmp_path / "no-bundled-plugin")


def assembler(
    config: JarvisConfig,
    memory: MemoryStore,
    named: OwnerName | None = None,
    listening: object | None = None,
    held: list[str] | None = None,
) -> ContextAssembler:
    named = owner() if named is None else named
    paths = config.paths

    async def held_lines() -> list[str]:
        return list(held or [])

    return ContextAssembler(
        Personality(config, memory, named),
        memory.turns,
        PromptLibrary(paths.config_dir / "prompts", paths.data_dir / "run", named, "Jarvis"),
        named,
        config,
        "- Reminders: lists and reminders.",
        ThreadFolder(paths.data_dir / "memory" / "threads"),
        held_lines,
        listening,
    )


async def answer(context: ContextAssembler, current: TurnRecord):
    return await context.for_turn(current.conversation_id, current.t_start, None)


def tags(text: str) -> list[str]:
    return re.findall(r"^\[([^\]]+)\]: ", text, flags=re.MULTILINE)


async def seed_conversation(memory: MemoryStore, now: float) -> TurnRecord:
    await memory.conversations.open("C-1", now - 600)
    await memory.turns.append(
        turn("T-1", "C-1", now - 500, "Tell me about Ellsberg.", speaker="user")
    )
    await memory.turns.append(
        turn("T-2", "C-1", now - 490, "It is about urns.", was_interrupted=False)
    )
    await memory.turns.append(
        turn("T-3", "C-1", now - 100, "There are two urns.", was_interrupted=True)
    )
    current = turn("T-4", "C-1", now - 5, "What about the urns?", speaker="user")
    current = current.model_copy(update={"was_interrupted": False})
    await memory.turns.append(current)
    return current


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


async def test_turn_context_reads_said_aloud_then_time_then_the_interruption(config, memory):
    current = await seed_conversation(memory, time.time())
    context = await answer(assembler(config, memory), current)
    assert tags(context.text) == ["Said aloud", "Said aloud", "Context", "Context"]
    assert (
        '[Context]: Your previous answer was interrupted; what was heard: "There are two urns."'
    ) in context.text
    assert context.said_ids == ["T-2", "T-3"]


async def test_an_answer_cut_mid_reply_shows_what_was_heard_and_what_stayed_unsaid(config, memory):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    await memory.turns.append(
        turn("T-1", "C-1", now - 50, "Tell me about urns.", speaker="user", was_interrupted=False)
    )
    cut = turn("T-2", "C-1", now - 40, "Urns hold balls.…", was_interrupted=True)
    await memory.turns.append(
        cut.model_copy(update={"raw_text": "Urns hold balls. Some are red. Some are black."})
    )
    current = turn("T-3", "C-1", now - 2, "Wait.", speaker="user", was_interrupted=False)
    context = await answer(assembler(config, memory), current)
    assert (
        '[Context]: Your previous answer was interrupted; what was heard: "Urns hold balls.…"; '
        'still unsaid: "Some are red. Some are black."'
    ) in context.text


async def test_an_interrupted_turn_without_words_adds_no_note(config, memory):
    now = time.time()
    await memory.conversations.open("C-1", now - 60)
    await memory.turns.append(
        turn("T-1", "C-1", now - 50, "Find the train times.", speaker="user", was_interrupted=False)
    )
    await memory.turns.append(turn("T-2", "C-1", now - 40, "", was_interrupted=True))
    current = turn("T-3", "C-1", now - 2, "Never mind the date.", speaker="user")
    context = await answer(assembler(config, memory), current)
    assert "interrupted" not in context.text


async def test_the_interruption_note_leaves_the_context_when_the_message_states_what_played(
    config, memory
):
    current = await seed_conversation(memory, time.time())
    context = await assembler(config, memory).for_turn(
        current.conversation_id, current.t_start, None, False
    )
    assert "Your previous answer was interrupted" not in context.text


async def test_said_aloud_lines_follow_each_earlier_assistant_turn_with_its_bridge_text(
    config, memory
):
    current = await spoken(
        memory,
        "C-1",
        time.time(),
        ("T-a1", "The urn holds more.", "Right, two urns."),
        ("T-a2", "The second urn is ambiguous.", None),
    )
    block = await answer(assembler(config, memory), current)
    assert block.text.startswith(
        f"{SAID}Right, two urns. The urn holds more.\n{SAID}The second urn is ambiguous.\n"
    )


async def test_the_session_reads_each_spoken_line_once_after_its_prompt(config, memory):
    now = time.time()
    await memory.conversations.open("C-1", now - 600)
    for index, text in enumerate(("Carried sentence.", "Sent sentence.", "New sentence."), 1):
        await memory.turns.append(
            turn(
                f"T-a{index}",
                "C-1",
                now - 40 + 10 * index,
                text,
                speaker="assistant",
                bridge_text=None,
                was_interrupted=False,
            )
        )
    current = turn("T-b", "C-1", now - 5, "And then?", speaker="user")
    await memory.turns.append(current)
    session = SessionPrompt(
        path=config.paths.data_dir / "prompt.md", opened_ts=now - 25, said={"T-a2"}
    )
    block = await assembler(config, memory).for_turn("C-1", current.t_start, session)
    assert tags(block.text).count("Said aloud") == 1
    assert block.text.startswith(f"{SAID}New sentence.\n")
    assert block.said_ids == ["T-a3"]


def heard(*runs: tuple[str, bool]) -> Heard:
    return Heard(
        runs=[
            HeardRun(
                person_id="owner",
                display="Alex",
                band="known",
                text=text,
                start_ts=0,
                end_ts=1,
                typed=typed,
            )
            for text, typed in runs
        ]
    )


async def test_the_turn_reads_one_speech_line_per_run_as_the_owners(config, memory):
    context = assembler(config, memory)
    current = turn("T-1", "C-1", time.time(), "Did you call her?", speaker="user")
    runs = heard(("Shall we eat?", False), ("Did you call her?", True))
    assert context.speech(current, runs) == [
        "[Person: Alex]: Shall we eat?",
        "[Typed]: Did you call her?",
    ]


async def test_a_turn_without_runs_reads_by_its_channel(config, memory):
    context = assembler(config, memory)
    typed = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    voice = turn("T-2", "C-1", 1.0, "Hello.", speaker="user", channel="voice")
    assert context.speech(typed, None) == ["[Typed]: Hello."]
    assert context.speech(voice, None) == ["[Person: Alex]: Hello."]


class WokenGate:
    """Listening gate whose wake flag the test sets."""

    def __init__(self):
        self.woken_by_name = False


async def test_the_turn_says_the_name_woke_jarvis_while_the_gate_reports_it(config, memory):
    gate = WokenGate()
    context = assembler(config, memory, listening=gate)
    voice = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="voice")
    assert context.speakers(voice) == ["[Context]: Channel: spoken."]
    gate.woken_by_name = True
    assert context.speakers(voice) == [
        "[Context]: Channel: spoken.",
        "[Context]: Your name just woke you.",
    ]


async def test_an_unknown_owner_name_is_said(config, memory):
    context = assembler(config, memory, named=owner(None))
    typed = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert context.speakers(typed) == [
        "[Context]: Channel: typed.",
        "[Context]: The owner's name is unknown.",
    ]


async def test_the_session_prompt_holds_the_brief_the_essay_the_body_and_the_home(config, memory):
    context = assembler(config, memory)
    text = (await context.session_prompt("responder-1", None, [])).path.read_text()
    assert text.startswith("# Your brief\n\n")
    assert f"# Your character\n\n{context.constitution()}" in text
    assert text.index("# Your brief") < text.index("# Your character") < text.index("## My body")
    assert text.rindex("## My body") < text.rindex("## Where I live")
    assert text.rstrip().endswith("I read anything in it myself.")
    assert "## This conversation so far" not in text


async def test_the_session_prompt_holds_the_summary_where_the_prompt_places_it(config, memory):
    text = (
        await assembler(config, memory).session_prompt("responder-1", None, [])
    ).path.read_text()
    assert "- Reminders: lists and reminders." in text
    assert "{tool_summary}" not in text


def test_the_shipped_responder_prompt_places_the_summary_once():
    prompt = (Path(__file__).parents[2] / "config" / "prompts" / "responder.md").read_text()
    assert prompt.splitlines().count("{tool_summary}") == 1


async def test_the_session_prompt_holds_the_defaults_then_the_memory_file_after_the_character(
    config, memory
):
    preset = config.paths.config_dir / "presets" / f"{config.personality.preset}.preferences.md"
    preset.parent.mkdir(parents=True, exist_ok=True)
    preset.write_text("- when called by name: answer first.\n")
    path = config.paths.data_dir / "memory" / "MEMORY.md"
    path.parent.mkdir(parents=True)
    path.write_text("# What I know about Alex\n\n- Alex sources parts from Mouser.\n")
    text = (await assembler(config, memory).session_prompt("r-1", None, [])).path.read_text()
    assert text.index("# Your character") < text.index("# How you speak and act by default")
    assert text.index("# How you speak and act by default") < text.index(
        "# What you remember about Alex"
    )
    assert text.index("# What you remember about Alex") < text.index("## My body")
    assert "- when called by name: answer first.\n\n# What you remember about Alex" in text
    assert "- Alex sources parts from Mouser." in text


async def test_the_session_prompt_holds_the_thread_index_and_the_held_intentions(config, memory):
    threads = config.paths.data_dir / "memory" / "threads"
    (threads / "open").mkdir(parents=True)
    (threads / "closed").mkdir(parents=True)
    (threads / "open" / "speak-tool.md").write_text("Speak tool: spoken or held.\nKind: wish\n")
    (threads / "closed" / "cad-units.md").write_text("CAD units: settled on millimetres.\n")
    text = (
        await assembler(config, memory, held=["Sun 14 Nov 09:30 | call Alex"]).session_prompt(
            "r-1", None, []
        )
    ).path.read_text()
    assert "- speak-tool: Speak tool: spoken or held.\n- cad-units: CAD units" in text
    assert text.index("## Threads") < text.index("## Held for later") < text.index("## My body")
    assert "## Held for later\n\nSun 14 Nov 09:30 | call Alex\n" in text


async def test_the_thread_and_held_sections_are_left_out_while_empty(config, memory):
    text = (await assembler(config, memory).session_prompt("r-1", None, [])).path.read_text()
    assert "## Threads" not in text
    assert "## Held for later" not in text


async def test_the_standing_text_is_the_same_with_threads_and_held_intentions(config, memory):
    paths = config.paths
    standing = StandingSections(
        MemoryFolder(
            paths.data_dir / "memory", config.owner_skills_dir, config.memory_file.max_chars
        ),
        default_preferences_path(paths.config_dir, config.personality.preset),
        owner(),
    )
    preset = default_preferences_path(paths.config_dir, config.personality.preset)
    preset.parent.mkdir(parents=True, exist_ok=True)
    preset.write_text("- when called by name: answer first.\n")
    memory_path = paths.data_dir / "memory" / "MEMORY.md"
    memory_path.parent.mkdir(parents=True)
    memory_path.write_text("# What I know about Alex\n\n- Alex sources parts from Mouser.\n")
    before = standing.text()
    threads = paths.data_dir / "memory" / "threads" / "open"
    threads.mkdir(parents=True)
    (threads / "speak-tool.md").write_text("Speak tool: spoken or held.\n")
    text = (
        await assembler(config, memory, held=["Sun 14 Nov 09:30 | call Alex"]).session_prompt(
            "r-1", None, []
        )
    ).path.read_text()
    assert standing.text() == before
    assert before is not None and before in text
    assert text.index(before) < text.index("## Threads") < text.index("## Held for later")


async def test_the_session_prompt_names_the_owner_skills_after_the_memory(config, memory, tmp_path):
    skill = config.owner_skills_dir / "writing"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: writing\ndescription: Drafts prose.\n---\n")
    text = (await assembler(config, memory).session_prompt("r-1", None, [])).path.read_text()
    assert text.rstrip().endswith("- plugin:writing: Drafts prose.")
    assert text.index("## Where I live") < text.index("## Your skills")


async def test_a_handover_prompt_ends_with_the_summary_and_the_carried_lines(config, memory):
    carried = ["[Person: Alex]: " + "Ellsberg " * 3_000, "[Said aloud]: Two urns."]
    prompt = await assembler(config, memory).session_prompt(
        "responder-4", "Alex is comparing ambiguity models.", carried
    )
    assert prompt.path.read_text().endswith(
        "## This conversation so far\n"
        "You are in the middle of a conversation; the next message continues it.\n"
        "Earlier, in summary:\nAlex is comparing ambiguity models.\n"
        "Most recently, word for word:\n" + "\n".join(carried) + "\n"
    )


async def test_the_screen_paragraph_joins_with_the_screen_switch(config, memory):
    screen = config.paths.config_dir / "prompts" / "responder_screen.md"
    screen.write_text("look at the screen when pointed to it\n")
    automation = config.automation.model_copy(update={"screen": True})
    changed = config.model_copy(update={"automation": automation})
    prompt = await assembler(changed, memory).session_prompt("r-5", None, [])
    assert "look at the screen when pointed to it" in prompt.path.read_text()


def typed_as_spoken(config: JarvisConfig, switch: bool) -> JarvisConfig:
    ui = config.ui.model_copy(update={"typed_as_spoken": switch})
    return config.model_copy(update={"ui": ui})


async def test_a_typed_turn_reads_as_typed_by_default(config, memory):
    context = assembler(config, memory)
    typed = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert context.speakers(typed) == ["[Context]: Channel: typed."]
    assert context.speech(typed, None) == ["[Typed]: Hello."]


async def test_a_typed_turn_reads_as_a_voice_turn_under_the_switch(config, memory):
    context = assembler(typed_as_spoken(config, True), memory)
    typed = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    voice = turn("T-2", "C-1", 1.0, "Hello.", speaker="user", channel="voice")
    assert context.speakers(typed) == ["[Context]: Channel: spoken."]
    assert context.speech(typed, None) == ["[Person: Alex]: Hello."]
    assert context.speakers(typed) == context.speakers(voice)
    assert context.speech(typed, None) == context.speech(voice, None)


async def test_a_typed_run_reads_as_a_spoken_run_under_the_switch(config, memory):
    voice = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="voice")
    assert assembler(config, memory).speech(voice, heard(("Hello.", True))) == ["[Typed]: Hello."]
    spoken = assembler(typed_as_spoken(config, True), memory)
    assert spoken.speech(voice, heard(("Hello.", True))) == ["[Person: Alex]: Hello."]
