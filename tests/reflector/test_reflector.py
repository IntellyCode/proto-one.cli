import datetime
import shutil
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from loguru import logger

from jarvis.contracts import ExchangeSummary, Intention
from jarvis.intentions.intention_store import IntentionStore
from jarvis.notes import Notes
from jarvis.notes.memory_folder import MemoryFolder
from jarvis.reflector.reflector import LAST_TS, Reflector
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.brain.conftest import REPO_CONFIG, intentions_of
from tests.fakes.fake_sdk_session import Hold
from tests.fakes.owner import owner
from tests.memory.samples import memory_file, turn

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.01, stop_reason="end_turn", is_error=False, result=""
)
SKILL = (
    "---\nname: supplier-emails\ndescription: Drafts supplier emails. Use when writing to a "
    "supplier.\n---\n\n# Supplier emails\n\n## Mistakes\n**Greeting** — *Context:* a quote "
    'request to Mouser. *Done:* opened with "Dear Sir or Madam". *Why it failed:* Alex writes '
    "to named people. *Preferred:* open with the contact's first name. *Why:* stated by Alex. "
    "*Status:* entry."
)
REPLY = f"=== MEMORY.md\n{memory_file()}=== skills/supplier-emails/SKILL.md\n{SKILL}\n"


def stamp(ts: float, day: bool = False) -> str:
    """Returns the time stamp of a turn line at `ts`, with the date when `day` is set."""
    moment = datetime.datetime.fromtimestamp(ts)
    return f"[{moment.strftime('%Y-%m-%d %H:%M' if day else '%H:%M')}]"


SPEAK = "Speak tool: spoken or held.\n\n## Summary\nThe speak tool.\n"
OWNERS = "---\nname: writing-style\ndescription: Alex's voice.\n---\n\n# Writing style\n"
THINKING = "---\nname: landau-thinking\ndescription: The method.\n---\n\n# Landau thinking\n"
TEMPLATE = "---\nname: skill-template\ndescription: The template.\n---\n\n# Skill template\n"
OWNER_THINKING = "---\nname: landau-thinking\ndescription: Mine.\n---\n\n# Owner's method\n"
OWNER_TEMPLATE = "---\nname: skill-template\ndescription: Mine.\n---\n\n# Owner's template\n"


@pytest.fixture
def settings(config):
    return config.memory_file.model_copy(update={"enabled": True})


@pytest.fixture
def folder(config, tmp_path) -> MemoryFolder:
    """The files the reflector keeps, to seed and to read."""
    skills = config.owner_skills_dir
    folder = MemoryFolder(config.paths.data_dir / "memory", skills, 6000)
    for slug, text in (
        ("writing-style", OWNERS),
        ("skill-template", OWNER_TEMPLATE),
        ("landau-thinking", OWNER_THINKING),
    ):
        (skills / slug).mkdir(parents=True)
        (skills / slug / "SKILL.md").write_text(text)
    return folder


@pytest.fixture
def defaults(tmp_path) -> Path:
    path = tmp_path / "jarvis.preferences.md"
    path.write_text("## Standing preferences\n- when called by name: answer first.\n")
    return path


@pytest.fixture
def plugin(tmp_path):
    root = tmp_path / "plugin"
    for slug, text in (("skill-template", TEMPLATE), ("landau-thinking", THINKING)):
        (root / "skills" / slug).mkdir(parents=True)
        (root / "skills" / slug / "SKILL.md").write_text(text)
    return root


def capped(config) -> Notes:
    """Returns the notes over the folders of `folder`."""
    return Notes(config.paths.data_dir / "memory", config.owner_skills_dir, 6000)


def new_york_time(text: str) -> float:
    """Reads a `YYYY-MM-DD HH:MM` local time in the America/New_York zone."""
    moment = datetime.datetime.fromisoformat(text)
    return moment.replace(tzinfo=ZoneInfo("America/New_York")).timestamp()


@pytest.fixture
async def learner(
    config, memory, gateway, prompts, folder, settings, character, plugin, defaults
) -> Reflector:
    shutil.copy(REPO_CONFIG / "prompts" / "reflector.md", config.paths.config_dir / "prompts")
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(
        turn("T-1", "C-1", 1_000.0, "Draft the Mouser email.", speaker="user")
    )
    await memory.turns.append(
        turn("T-2", "C-1", 1_002.0, "Dear Sir or Madam, ...", speaker="assistant")
    )
    await memory.turns.append(
        turn("T-3", "C-1", 1_004.0, "No, open with Ben's first name.", speaker="user")
    )
    return Reflector(
        gateway,
        prompts,
        memory.turns,
        memory.exchanges,
        memory.kv,
        capped(config),
        intentions_of(memory),
        settings,
        owner(),
        "Jarvis",
        character,
        plugin,
        defaults,
        new_york_time,
    )


async def test_a_run_writes_the_memory_file_and_a_skill_entry_from_the_correction(
    learner, gateway, memory, folder, config, settings, defaults
):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    assert folder.memory() == memory_file()
    assert folder.skill("supplier-emails") == SKILL + "\n"
    written = config.owner_plugin_dir / "skills" / "supplier-emails" / "SKILL.md"
    assert written.read_text() == SKILL + "\n"
    assert folder.owned() == ["supplier-emails"]
    assert await memory.kv.get(LAST_TS) == "1004.0"
    [options] = gateway.opens
    assert (options["role"], options["effort"], options["job_id"]) == (
        "memory",
        "medium",
        "reflector",
    )
    assert options["max_budget_usd"] == settings.budget_usd
    assert options["cwd"] == config.paths.data_dir / "run" / "memory"
    [message] = gateway.sessions[0].prompts
    assert "# The memory file\nempty" in message
    assert (
        "# How you speak and act by default\n## Standing preferences\n- when called by name"
        in message
    )
    assert "# The character\nI am Jarvis." in message
    assert "# The responder brief\n" in message
    assert "{tool_summary}" not in message
    assert "The character, the responder brief and the default preferences below are fixed" in (
        message
    )
    assert "# The skill template" not in message
    system = (config.paths.data_dir / "run" / "memory" / "system_prompt.md").read_text()
    assert system.index("# Reflector") < system.index(THINKING) < system.index(TEMPLATE)
    assert "# The skill landau-thinking" in system
    assert "Owner's method" not in system and "Owner's template" not in system
    assert "# Your skills\nnone" in message
    assert "# The owner's skills\nwriting-style\n" in message
    assert "# The owner's skills named in the conversation\nnone" in message
    assert message.endswith(
        f"{stamp(1_000.0, day=True)} Alex: Draft the Mouser email.\n"
        f"{stamp(1_002.0)} Jarvis [reply]: Dear Sir or Madam, ...\n"
        f"{stamp(1_004.0)} Alex: No, open with Ben's first name."
    )
    await learner.run()
    assert len(gateway.opens) == 1


async def test_the_next_run_reads_the_files_and_the_new_turns_alone(learner, gateway, memory):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    gateway.script("memory", [TextDelta(text="NOTHING NEW"), RESULT])
    await learner.run()
    await memory.turns.append(turn("T-4", "C-1", 1_006.0, "Thanks.", speaker="user"))
    await learner.run()
    message = gateway.sessions[1].prompts[0]
    assert "- Alex sources parts from Mouser." in message
    assert (
        "# Your skills\n=== skills/supplier-emails/SKILL.md\n---\nname: supplier-emails" in message
    )
    assert message.endswith(
        f"# The conversation C-1 since the last pass\n{stamp(1_006.0, day=True)} Alex: Thanks."
    )
    assert await memory.kv.get(LAST_TS) == "1006.0"


async def test_a_recent_section_of_any_length_is_written_and_its_turns_are_read(
    learner, gateway, folder, memory
):
    dated = "".join(f"- 2026-11-{day:02d} a day\n" for day in range(1, 17))
    gateway.script(
        "memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file(recent=dated)}"), RESULT]
    )
    await learner.run()
    assert folder.memory() == memory_file(recent=dated)
    assert await memory.kv.get(LAST_TS) is not None


async def test_a_reply_without_the_three_sections_writes_nothing(learner, gateway, folder, memory):
    gateway.script("memory", [TextDelta(text="=== MEMORY.md\n- Alex drinks tea.\n"), RESULT])
    await learner.run()
    assert folder.memory() == ""
    assert await memory.kv.get(LAST_TS) is None


async def test_a_result_over_the_guard_is_refused_with_a_warning_and_its_turns_wait(
    config, memory, gateway, prompts, settings, learner, character, plugin, defaults
):
    guarded = Notes(config.paths.data_dir / "memory", config.owner_skills_dir, 500)
    guard = Reflector(
        gateway,
        prompts,
        memory.turns,
        memory.exchanges,
        memory.kv,
        guarded,
        intentions_of(memory),
        settings,
        owner(),
        "Jarvis",
        character,
        plugin,
        defaults,
        new_york_time,
    )
    messages = []
    sink = logger.add(lambda message: messages.append(message.record), level="WARNING")
    gateway.script(
        "memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file('- a line\n' * 100)}"), RESULT]
    )
    await guard.run()
    logger.remove(sink)
    assert guarded.standing() == ""
    assert await memory.kv.get(LAST_TS) is None
    assert len(gateway.sessions) == 1
    assert any("refused" in record["message"] for record in messages)


@pytest.mark.parametrize(
    "reply",
    [
        [TextDelta(text="I learned that Alex likes first names."), RESULT],
        [TextDelta(text=REPLY), RESULT.model_copy(update={"is_error": True})],
    ],
)
async def test_an_unusable_reply_writes_nothing_and_keeps_the_turns(
    learner, gateway, folder, memory, reply
):
    gateway.script("memory", reply)
    await learner.run()
    assert folder.memory() == "" and folder.owned() == []
    assert await memory.kv.get(LAST_TS) is None
    assert gateway.sessions[0].closed


async def test_start_runs_in_the_background_and_close_waits_then_runs_again(
    learner, gateway, folder
):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    learner.start()
    await learner.close()
    assert folder.memory().startswith("# What I know about Alex")
    assert len(gateway.opens) == 1


async def test_a_switched_off_pass_runs_never(
    config, memory, gateway, prompts, folder, settings, character, plugin, defaults
):
    off = settings.model_copy(update={"enabled": False})
    learner = Reflector(
        gateway,
        prompts,
        memory.turns,
        memory.exchanges,
        memory.kv,
        capped(config),
        intentions_of(memory),
        off,
        owner(),
        "Jarvis",
        character,
        plugin,
        defaults,
        new_york_time,
    )
    learner.start()
    await learner.close()
    assert gateway.opens == []


async def test_the_pass_refuses_an_owners_skill_edit_without_his_instruction(
    learner, gateway, folder
):
    edit = (
        f"=== MEMORY.md\n{memory_file('- Alex writes plainly.\n')}"
        f"=== skills/writing-style/SKILL.md\n{OWNERS}new\n"
    )
    gateway.script("memory", [TextDelta(text=edit), RESULT])
    await learner.run()
    assert folder.skill("writing-style") == OWNERS
    assert folder.memory() == memory_file("- Alex writes plainly.\n")


async def test_a_quote_absent_from_the_turns_leaves_the_owners_skill_as_it_is(
    learner, gateway, folder
):
    edit = f"=== skills/writing-style/SKILL.md instructed: change writing-style\n{OWNERS}new\n"
    gateway.script("memory", [TextDelta(text=edit), RESULT])
    await learner.run()
    assert folder.skill("writing-style") == OWNERS


async def test_the_pass_edits_an_owners_skill_he_told_jarvis_to_change(
    learner, gateway, folder, memory
):
    words = "Add to my writing style skill: short sentences."
    await memory.turns.append(turn("T-9", "C-1", 1_009.0, words, speaker="user"))
    edit = (
        '=== skills/writing-style/SKILL.md instructed: "add to my writing style skill"\n'
        f"{OWNERS}- Short sentences.\n"
    )
    gateway.script("memory", [TextDelta(text=edit), RESULT])
    await learner.run()
    assert folder.skill("writing-style") == OWNERS + "- Short sentences.\n"
    message = gateway.sessions[0].prompts[0]
    assert (
        "# The owner's skills named in the conversation\n"
        f"=== skills/writing-style/SKILL.md\n{OWNERS}" in message
    )
    assert folder.owned() == []


async def test_the_pass_edits_a_skill_it_owns(learner, gateway, folder, memory):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    await memory.turns.append(turn("T-9", "C-1", 1_009.0, "Sign with Alex only.", speaker="user"))
    gateway.script(
        "memory",
        [
            TextDelta(text=f"=== skills/supplier-emails/SKILL.md\n{SKILL}\n**Sign-off** — ..."),
            RESULT,
        ],
    )
    await learner.run()
    assert folder.skill("supplier-emails").endswith("**Sign-off** — ...\n")


async def test_close_returns_at_the_timeout_and_the_next_start_catches_up(
    config, memory, gateway, prompts, folder, settings, learner, character, plugin, defaults
):
    short = settings.model_copy(update={"shutdown_timeout_s": 0.1})
    cut = Reflector(
        gateway,
        prompts,
        memory.turns,
        memory.exchanges,
        memory.kv,
        capped(config),
        intentions_of(memory),
        short,
        owner(),
        "Jarvis",
        character,
        plugin,
        defaults,
        new_york_time,
    )
    gateway.script("memory", [Hold()])
    await cut.close()
    assert gateway.sessions[0].closed
    assert await memory.kv.get(LAST_TS) is None
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    learner.start()
    await learner.close()
    assert await memory.kv.get(LAST_TS) == "1004.0"


async def test_a_second_correction_creates_the_skill_with_the_waiting_one(learner, gateway, folder):
    waiting = memory_file().replace(
        "## Mistakes\nnone",
        "## Mistakes\n"
        "supplier emails: a Digikey quote; opened with Dear Sir; Alex asked for first names",
    )
    folder.write({"MEMORY.md": waiting}, set())
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    assert waiting in gateway.sessions[0].prompts[0]
    assert folder.skill("supplier-emails") == SKILL + "\n"
    assert folder.owned() == ["supplier-emails"]


async def test_the_run_reads_kept_turns_alone(learner, gateway, memory):
    gateway.script("memory", [TextDelta(text="NOTHING NEW"), RESULT])
    await memory.turns.append(
        turn("T-4", "C-1", 1_006.0, "A secret.", speaker="user", off_record=True)
    )
    await memory.turns.append(
        turn("T-5", "C-1", 1_008.0, "Between us.", speaker="assistant", off_record=True)
    )
    await learner.run()
    message = gateway.sessions[0].prompts[0]
    assert "secret" not in message and "Between us" not in message
    assert message.endswith(f"{stamp(1_004.0)} Alex: No, open with Ben's first name.")


async def test_edits_change_the_memory_file_and_an_owned_skill_in_place(
    learner, gateway, folder, memory
):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    await memory.turns.append(turn("T-9", "C-1", 1_009.0, "Sign with Alex only.", speaker="user"))
    edits = (
        "=== MEMORY.md\n"
        "--- replace\n- Alex sources parts from Mouser.\n+++\n- Alex sources parts from Digikey.\n"
        "--- append ## Standing preferences\nemails: sign with Alex only\n"
        "--- section ## Recent\n## Recent\n- 2026-11-27 drafting supplier emails\n"
        "=== skills/supplier-emails/SKILL.md summary: supplier-emails: sign-off\n"
        "--- append ## Mistakes\n**Sign-off** — *Status:* entry.\n"
    )
    gateway.script("memory", [TextDelta(text=edits), RESULT])
    await learner.run()
    text = folder.memory()
    assert "- Alex sources parts from Digikey." in text and "Mouser" not in text
    assert "## Standing preferences\nemails: sign with Alex only\n\n## Recent\n" in text
    assert "- 2026-11-27 drafting supplier emails\n\n## Mistakes" in text
    assert folder.skill("supplier-emails").endswith("**Sign-off** — *Status:* entry.\n")
    assert await memory.kv.get(LAST_TS) == "1009.0"


async def test_a_delete_removes_its_text_and_a_skipped_edit_logs_its_name(
    learner, gateway, folder, memory
):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    await memory.turns.append(turn("T-9", "C-1", 1_009.0, "Forget Mouser.", speaker="user"))
    edits = (
        "=== MEMORY.md\n--- delete\n- Alex sources parts from Mouser.\n"
        "--- replace\nabsent text\n+++\nnew\n"
    )
    gateway.script("memory", [TextDelta(text=edits), RESULT])
    messages = []
    sink = logger.add(lambda message: messages.append(message.record["message"]), level="DEBUG")
    await learner.run()
    logger.remove(sink)
    assert folder.memory() == memory_file(facts="")
    assert any(
        "Memory edit skipped: path=MEMORY.md kind=replace section='-' chars=19" in line
        for line in messages
    )
    assert not any("absent text" in line for line in messages)


async def test_edits_that_all_skip_write_nothing_and_move_the_mark(
    learner, gateway, folder, memory
):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    await memory.turns.append(turn("T-9", "C-1", 1_009.0, "Thanks.", speaker="user"))
    gateway.script("memory", [TextDelta(text="=== MEMORY.md\n--- delete\nabsent\n"), RESULT])
    await learner.run()
    assert folder.memory() == memory_file()
    assert await memory.kv.get(LAST_TS) == "1009.0"


async def test_the_owners_skill_edits_need_his_instruction(learner, gateway, folder):
    edit = "=== skills/writing-style/SKILL.md\n--- append ## Writing style\nshort sentences\n"
    gateway.script("memory", [TextDelta(text=edit), RESULT])
    await learner.run()
    assert folder.skill("writing-style") == OWNERS


async def test_each_turn_is_followed_by_the_exchange_summaries_stamped_before_the_next(
    learner, gateway, memory
):
    await memory.exchanges.append(
        ExchangeSummary(ref="E-1", conversation_id="C-1", ts=1_002.5, summary="searched the mail")
    )
    gateway.script("memory", [TextDelta(text="NOTHING NEW"), RESULT])
    await learner.run()
    day = datetime.datetime.fromtimestamp(1_000.0).strftime("%Y-%m-%d %H:%M")
    clock = datetime.datetime.fromtimestamp(1_002.0).strftime("%H:%M")
    later = datetime.datetime.fromtimestamp(1_004.0).strftime("%H:%M")
    prompt = gateway.sessions[0].prompts[0]
    assert "# The conversation C-1 since the last pass\n" in prompt
    assert prompt.endswith(
        f"[{day}] Alex: Draft the Mouser email.\n"
        f"[{clock}] Jarvis [reply]: Dear Sir or Madam, ...\n"
        "(Jarvis's tools: searched the mail)\n"
        f"[{later}] Alex: No, open with Ben's first name."
    )


async def test_each_exchange_summary_is_read_once(learner, gateway, memory):
    await memory.exchanges.append(
        ExchangeSummary(ref="E-1", conversation_id="C-1", ts=1_002.5, summary="searched the mail")
    )
    gateway.script("memory", [TextDelta(text="NOTHING NEW"), RESULT])
    await learner.run()
    await memory.exchanges.append(
        ExchangeSummary(ref="E-2", conversation_id="C-1", ts=1_009.5, summary="sent the draft")
    )
    await memory.turns.append(turn("T-9", "C-1", 1_009.0, "Thanks.", speaker="user"))
    gateway.script("memory", [TextDelta(text="NOTHING NEW"), RESULT])
    await learner.run()
    second = gateway.sessions[1].prompts[0]
    assert "(Jarvis's tools: sent the draft)" in second
    assert "searched the mail" not in second


async def test_a_problems_block_is_refused_and_its_turns_wait(learner, gateway, folder, memory):
    first = '=== problems.md\n## 2026-12-02 19:49 | wish | Read handwriting\nsaid: "Read this."\n'
    gateway.script("memory", [TextDelta(text=first), RESULT])
    await learner.run()
    assert not (folder.root / "problems.md").exists()
    assert await memory.kv.get(LAST_TS) is None


async def test_a_thread_block_creates_the_thread_in_its_folder(learner, gateway, folder):
    reply = f"=== threads/open/speak-tool.md\n{SPEAK}"
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    assert (folder.root / "threads" / "open" / "speak-tool.md").read_text() == SPEAK


async def test_an_operations_block_moves_the_thread_and_keeps_one_copy(
    learner, gateway, folder, memory
):
    open_thread = folder.root / "threads" / "open" / "speak-tool.md"
    open_thread.parent.mkdir(parents=True)
    open_thread.write_text(
        "Speak tool: spoken or held.\n\n## Summary\nSpeak tool.\n\n## Said\n"
        '- 2026-12-05 19:59 Alex: "a"\n'
    )
    reply = '=== threads/closed/speak-tool.md\n--- append ## Said\n- 2026-12-06 10:00 Alex: "b"\n'
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    assert not open_thread.exists()
    closed = folder.root / "threads" / "closed" / "speak-tool.md"
    assert closed.read_text().endswith('- 2026-12-06 10:00 Alex: "b"\n')


async def test_the_message_holds_every_thread_and_no_index(learner, gateway, folder, memory):
    threads = folder.root / "threads" / "open"
    threads.mkdir(parents=True)
    (threads / "speak-tool.md").write_text("Speak tool: spoken or held.\n")
    gateway.script("memory", [RESULT])
    await learner.run()
    [message] = gateway.sessions[0].prompts
    assert "# The threads\n=== threads/open/speak-tool.md\nSpeak tool: spoken or held." in message
    assert "# Held for later\nnone" in message and "- speak-tool:" not in message


async def test_the_message_holds_the_open_clock_intentions_after_review_today(
    learner, gateway, memory
):
    await IntentionStore(memory.database).add(
        Intention(
            intention_id="I-1",
            text="Ask Anna whether the quote came in.",
            due_ts=datetime.datetime(2026, 3, 9, 9, 0).timestamp(),
            status="open",
            created_ts=1_000.0,
        )
    )
    gateway.script("memory", [RESULT])
    await learner.run()
    [message] = gateway.sessions[0].prompts
    held = message.split("# Held for later\n")[1].split("\n\n# ")[0]
    assert held == "2026-03-09 09:00 | Ask Anna whether the quote came in."
    assert message.index("# Review today") < message.index("# Held for later")
    assert message.index("# Held for later") < message.index("# The owner's skills\n")


async def test_an_invalid_thread_block_is_skipped_with_a_warning_and_the_rest_is_written(
    learner, gateway, folder, memory
):
    reply = (
        "=== threads/open/speak-tool.md\nSpeak tool: spoken or held.\n"
        "=== threads/open/mira-quote.md\nMira quote.\n\n## Summary\nThe quote is due.\n" + REPLY
    )
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    messages = []
    sink = logger.add(lambda message: messages.append(message.record["message"]), level="WARNING")
    await learner.run()
    logger.remove(sink)
    assert not (folder.root / "threads" / "open" / "speak-tool.md").exists()
    assert (folder.root / "threads" / "open" / "mira-quote.md").is_file()
    assert folder.memory() == memory_file()
    assert await memory.kv.get(LAST_TS) == "1004.0"
    assert (
        "Reflector skips thread threads/open/speak-tool.md: "
        "The thread has no text under ## Summary." in messages
    )


async def test_a_reply_writes_a_thread_a_memory_block_and_a_skill(learner, gateway, folder, memory):
    reply = f"=== threads/open/speak-tool.md\n{SPEAK}" + REPLY
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    thread = folder.root / "threads" / "open" / "speak-tool.md"
    assert thread.read_text() == SPEAK
    assert folder.memory() == memory_file()
    assert folder.skill("supplier-emails") == SKILL + "\n"
    assert await memory.kv.get(LAST_TS) == "1004.0"


async def test_a_whole_text_block_revises_an_open_thread_in_the_closed_folder(
    learner, gateway, folder
):
    open_thread = folder.root / "threads" / "open" / "speak-tool.md"
    open_thread.parent.mkdir(parents=True)
    open_thread.write_text("Speak tool: old.\n\n## Summary\nOld.\n")
    reply = (
        "=== threads/closed/speak-tool.md\nSpeak tool: settled on held speech.\n\n"
        "## Summary\nSettled on held speech.\n"
    )
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    closed = folder.root / "threads" / "closed" / "speak-tool.md"
    assert not open_thread.exists()
    assert closed.read_text() == (
        "Speak tool: settled on held speech.\n\n## Summary\nSettled on held speech.\n"
    )
    assert list((folder.root / "threads").glob("*/speak-tool.md")) == [closed]


async def test_a_thread_operation_on_an_absent_slug_is_skipped_and_logged(learner, gateway, folder):
    reply = '=== threads/open/speak-tool.md\n--- append ## Said\n- 2026-12-06 10:00 Alex: "b"\n'
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    messages = []
    sink = logger.add(lambda message: messages.append(message.record["message"]), level="WARNING")
    await learner.run()
    logger.remove(sink)
    assert not (folder.root / "threads" / "open" / "speak-tool.md").exists()
    assert "Reflector skips edits to thread speak-tool: it is absent" in messages


async def test_a_timed_intention_block_is_stored_as_an_open_clock_intention(
    learner, gateway, memory
):
    reply = (
        "=== intentions/quote-mira-vance.md\n"
        "due: 2026-03-09 09:00\n"
        "Ask Anna whether the quote came in."
    )
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    (held,) = await IntentionStore(memory.database).open()
    assert held.text == "Ask Anna whether the quote came in."
    assert (
        held.due_ts
        == datetime.datetime(2026, 3, 9, 9, 0, tzinfo=ZoneInfo("America/New_York")).timestamp()
    )


async def test_a_new_intention_block_for_a_slug_replaces_the_open_one_it_held(
    learner, gateway, memory
):
    def block(due: str, text: str) -> list:
        reply = f"=== intentions/quote-mira-vance.md\ndue: {due}\n{text}"
        return [TextDelta(text=reply), RESULT]

    gateway.script("memory", block("2026-03-09 09:00", "Ask about the quote."))
    gateway.script("memory", block("2026-03-10 09:00", "Ask again about the quote."))
    await learner.run()
    await memory.turns.append(turn("T-4", "C-1", 1_006.0, "Thanks.", speaker="user"))
    await learner.run()
    (held,) = await IntentionStore(memory.database).open()
    assert held.text == "Ask again about the quote."


CLOSABLE = (
    "Quote to Maya: sent.\n\n## Summary\nThe quote to Maya.\n\n## Said\n"
    '- 2026-12-04 10:00 Alex: "Send it."\n\n'
    "## Where it stands\nSent on 2026-12-04.\n\n## Open questions\nWhether she answers by Friday.\n"
)


async def test_the_message_reviews_each_open_thread_with_its_date_and_open_questions(
    learner, gateway, folder
):
    root = folder.root / "threads"
    (root / "open").mkdir(parents=True)
    (root / "closed").mkdir()
    (root / "open" / "maya-quote.md").write_text(CLOSABLE)
    (root / "closed" / "old.md").write_text("Old.\n\n## Open questions\nnone\n")
    today = datetime.date.today().isoformat()
    gateway.script("memory", [RESULT])
    await learner.run()
    [message] = gateway.sessions[0].prompts
    review = message.split("# Review today\n")[1].split("\n\n# ")[0]
    assert review == f"- maya-quote (last changed {today}): Whether she answers by Friday."


async def test_a_close_block_moves_the_thread_and_appends_its_reason_to_where_it_stands(
    learner, gateway, folder, memory
):
    root = folder.root / "threads"
    (root / "open").mkdir(parents=True)
    (root / "open" / "maya-quote.md").write_text(CLOSABLE)
    reply = "=== close threads/open/maya-quote.md\nThe email went out; chasing is Alex's alone.\n"
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    assert not (root / "open" / "maya-quote.md").exists()
    today = datetime.date.today().isoformat()
    expected = CLOSABLE.replace(
        "Sent on 2026-12-04.\n",
        "Sent on 2026-12-04.\n"
        f"Closed in review on {today}: The email went out; chasing is Alex's alone.\n",
    )
    assert (root / "closed" / "maya-quote.md").read_text() == expected
    assert await memory.kv.get(LAST_TS) == "1004.0"


async def test_a_close_block_for_a_closed_or_absent_thread_changes_nothing(
    learner, gateway, folder, memory
):
    root = folder.root / "threads"
    (root / "closed").mkdir(parents=True)
    (root / "closed" / "old.md").write_text(CLOSABLE)
    reply = "=== close threads/open/old.md\nDone.\n=== close threads/open/ghost.md\nDone.\n"
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    assert (root / "closed" / "old.md").read_text() == CLOSABLE
    assert not (root / "closed" / "ghost.md").exists()
    assert await memory.kv.get(LAST_TS) == "1004.0"


async def test_a_close_block_leaving_an_invalid_thread_is_skipped_and_the_run_still_completes(
    learner, gateway, folder, memory
):
    root = folder.root / "threads"
    (root / "open").mkdir(parents=True)
    (folder.root / "MEMORY.md").write_text(memory_file())
    (root / "open" / "legacy.md").write_text("Legacy.\n\n## Where it stands\nWaiting.\n")
    reply = (
        "=== MEMORY.md\n--- append ## Facts\n- APPENDED LINE\n"
        "=== close threads/open/legacy.md\nDone.\n"
    )
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    messages = []
    sink = logger.add(lambda message: messages.append(message.record["message"]), level="WARNING")
    await learner.run()
    await learner.run()
    logger.remove(sink)
    assert (root / "open" / "legacy.md").read_text() == "Legacy.\n\n## Where it stands\nWaiting.\n"
    assert not (root / "closed").exists()
    assert folder.memory().count("- APPENDED LINE") == 1
    assert await memory.kv.get(LAST_TS) == "1004.0"
    assert (
        "Reflector skips closing thread threads/open/legacy.md: "
        "The thread has no text under ## Summary." in messages
    )


async def test_an_exchange_summary_of_an_off_the_record_turn_is_left_out(learner, gateway, memory):
    await memory.exchanges.append(
        ExchangeSummary(ref="T-1", conversation_id="C-1", ts=1_002.5, summary="searched the mail")
    )
    await memory.turns.set_off_record("T-1")
    gateway.script("memory", [TextDelta(text="NOTHING NEW"), RESULT])
    await learner.run()
    assert "searched the mail" not in gateway.sessions[0].prompts[0]


async def test_a_reminder_with_an_impossible_date_leaves_the_held_one_open(
    learner, gateway, memory
):
    for due in ("2026-03-09 09:00", "2026-13-01 09:00"):
        reply = f"=== intentions/quote-mira-vance.md\ndue: {due}\nAsk about the quote."
        gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    await memory.turns.append(turn("T-4", "C-1", 1_006.0, "Thanks.", speaker="user"))
    await learner.run()
    (held,) = await IntentionStore(memory.database).open()
    assert held.text == "Ask about the quote."
    assert await memory.kv.get(LAST_TS) == "1004.0"


async def test_a_reminder_without_a_due_time_is_skipped_and_the_next_one_is_held(
    learner, gateway, memory
):
    reply = (
        "=== intentions/flour-order.md\nsoon\nAsk the mill.\n"
        "=== intentions/compost-bin.md\ndue: 2026-03-11 08:00\nTurn the compost."
    )
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    (held,) = await IntentionStore(memory.database).open()
    assert held.text == "Turn the compost."
    assert await memory.kv.get(LAST_TS) == "1004.0"


async def test_edits_of_an_absent_skill_write_no_file_and_the_rest_is_written(
    learner, gateway, folder, memory
):
    reply = (
        f"=== MEMORY.md\n{memory_file()}=== skills/absent/SKILL.md\n--- append ## Mistakes\nshort\n"
    )
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    assert folder.skill("absent") == "" and folder.owned() == []
    assert folder.memory() == memory_file()
    assert await memory.kv.get(LAST_TS) == "1004.0"


def history(skills: Path) -> list[str]:
    """The commit messages of the skills folder, newest first."""
    log = ["git", "-C", str(skills), "log", "--format=%an|%s"]
    return subprocess.run(log, capture_output=True, text=True, check=True).stdout.splitlines()


@pytest.fixture
def repository(folder, config) -> Path:
    """The owner's skills folder under git, his skills committed."""
    skills = config.owner_skills_dir
    for args in (
        ("init", "-q"),
        ("config", "user.name", "Alex"),
        ("config", "user.email", "alex@example.com"),
        ("add", "-A"),
        ("commit", "-qm", "Initial"),
    ):
        subprocess.run(["git", "-C", str(skills), *args], check=True)
    return skills


async def test_a_failed_run_has_committed_the_owners_skill_edits_before_asking(
    repository, learner, gateway
):
    (repository / "writing-style" / "SKILL.md").write_text(OWNERS + "edited\n")
    gateway.script("memory", [RESULT.model_copy(update={"is_error": True})])
    await learner.run()
    assert history(repository) == ["Alex|Owner edits", "Alex|Initial"]


async def test_the_summary_of_a_skill_block_is_its_commit_message(repository, learner, gateway):
    reply = f"=== skills/supplier-emails/SKILL.md summary: supplier emails: first names\n{SKILL}\n"
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    await learner.run()
    assert history(repository)[0] == "Jarvis|supplier emails: first names"
