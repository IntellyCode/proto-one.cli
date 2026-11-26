import shutil

import pytest

from jarvis.brain.memory_pass import LAST_TS, MemoryPass
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.brain.conftest import REPO_CONFIG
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


OWNERS = "---\nname: writing-style\ndescription: Alex's voice.\n---\n\n# Writing style\n"
TEMPLATE = "---\nname: skill-template\ndescription: The template.\n---\n\n# Skill template\n"


@pytest.fixture
def settings(config, tmp_path):
    return config.memory_file.model_copy(
        update={"enabled": True, "skills_dir": tmp_path / "skills"}
    )


@pytest.fixture
def folder(config, settings) -> MemoryFolder:
    folder = MemoryFolder(config.paths.data_dir / "memory", settings.skills_dir, 6000)
    for slug, text in (("writing-style", OWNERS), ("skill-template", TEMPLATE)):
        (settings.skills_dir / slug).mkdir(parents=True)
        (settings.skills_dir / slug / "SKILL.md").write_text(text)
    return folder


@pytest.fixture
async def learner(config, memory, gateway, prompts, folder, settings) -> MemoryPass:
    shutil.copy(REPO_CONFIG / "prompts" / "memory_pass.md", config.paths.config_dir / "prompts")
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
    return MemoryPass(
        gateway, prompts, memory.turns, memory.kv, folder, settings, owner(), "Jarvis"
    )


async def test_a_run_writes_the_memory_file_and_a_skill_entry_from_the_correction(
    learner, gateway, memory, folder, config, settings
):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    assert folder.memory() == memory_file()
    assert folder.skill("supplier-emails") == SKILL + "\n"
    assert folder.owned() == ["supplier-emails"]
    assert await memory.kv.get(LAST_TS) == "1004.0"
    [options] = gateway.opens
    assert (options["role"], options["effort"], options["job_id"]) == (
        "memory",
        "medium",
        "memory-pass",
    )
    assert options["max_budget_usd"] == settings.budget_usd
    assert options["cwd"] == config.paths.data_dir / "run" / "memory"
    [message] = gateway.sessions[0].prompts
    assert "# The memory file (6000 characters at most)\nempty" in message
    assert f"# The skill template\n{TEMPLATE}" in message
    assert "# Your skills\nnone" in message
    assert "# The owner's skills\nwriting-style\n" in message
    assert "# The owner's skills named in the conversation\nnone" in message
    assert message.endswith(
        "Alex: Draft the Mouser email.\nJarvis: Right, Dear Sir or Madam, ...\n"
        "Alex: No, open with Ben's first name."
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
    assert message.endswith("# The conversation since the last pass\nAlex: Thanks.")
    assert await memory.kv.get(LAST_TS) == "1006.0"


async def test_a_memory_file_over_the_cap_goes_back_to_be_shortened(learner, gateway, folder):
    long = "=== MEMORY.md\n" + memory_file("- a line\n" * 1_000)
    gateway.script("memory", [TextDelta(text=long), RESULT])
    gateway.script(
        "memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file('- a line\n')}"), RESULT]
    )
    await learner.run()
    assert folder.memory() == memory_file("- a line\n")
    shorten = gateway.sessions[1].prompts[0]
    assert (
        shorten.startswith("# Shorten\nThe memory file below holds 9")
        and "Rewrite it within 6000 characters, aiming for 4000, and 15 lines under Recent"
        in shorten
    )


async def test_a_shortened_file_still_over_the_cap_goes_back_a_second_time(
    learner, gateway, folder
):
    long = "=== MEMORY.md\n" + memory_file("- a line\n" * 1_000)
    gateway.script("memory", [TextDelta(text=long), RESULT])
    gateway.script("memory", [TextDelta(text=long), RESULT])
    gateway.script(
        "memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file('- a line\n')}"), RESULT]
    )
    await learner.run()
    assert folder.memory() == memory_file("- a line\n")
    assert len(gateway.sessions) == 3


async def test_a_recent_section_over_its_line_cap_goes_back_to_be_shortened(
    learner, gateway, folder
):
    dated = "".join(f"- 2026-11-{day:02d} a day\n" for day in range(1, 17))
    gateway.script(
        "memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file(recent=dated)}"), RESULT]
    )
    gateway.script(
        "memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file(recent=dated[20:])}"), RESULT]
    )
    await learner.run()
    assert len(folder.memory().split("## Recent")[1].split("## Corr")[0].split()) < 16 * 4
    assert "holds 16 lines under Recent, over 15" in gateway.sessions[1].prompts[0]


async def test_a_reply_without_the_three_sections_writes_nothing(learner, gateway, folder, memory):
    gateway.script("memory", [TextDelta(text="=== MEMORY.md\n- Alex drinks tea.\n"), RESULT])
    await learner.run()
    assert folder.memory() == ""
    assert await memory.kv.get(LAST_TS) is None


async def test_a_reply_still_over_the_cap_writes_nothing_and_keeps_the_turns(
    learner, gateway, folder, memory
):
    long = "=== MEMORY.md\n" + memory_file("- a line\n" * 1_000)
    gateway.script("memory", [TextDelta(text=long), RESULT])
    gateway.script("memory", [TextDelta(text=long), RESULT])
    await learner.run()
    assert folder.memory() == ""
    assert await memory.kv.get(LAST_TS) is None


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


async def test_a_switched_off_pass_runs_never(memory, gateway, prompts, folder, settings):
    off = settings.model_copy(update={"enabled": False})
    learner = MemoryPass(gateway, prompts, memory.turns, memory.kv, folder, off, owner(), "Jarvis")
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
    memory, gateway, prompts, folder, settings, learner
):
    short = settings.model_copy(update={"shutdown_timeout_s": 0.1})
    cut = MemoryPass(gateway, prompts, memory.turns, memory.kv, folder, short, owner(), "Jarvis")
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
        "## Corrections waiting for a skill\nnone",
        "## Corrections waiting for a skill\n"
        "supplier emails: a Digikey quote; opened with Dear Sir; Alex asked for first names",
    )
    folder.write({"MEMORY.md": waiting}, set())
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.run()
    assert waiting in gateway.sessions[0].prompts[0]
    assert folder.skill("supplier-emails") == SKILL + "\n"
    assert folder.owned() == ["supplier-emails"]


async def test_catch_up_waits_for_a_quick_run(learner, gateway, folder):
    gateway.script("memory", [TextDelta(text=REPLY), RESULT])
    await learner.catch_up()
    assert folder.owned() == ["supplier-emails"]


async def test_catch_up_returns_at_its_timeout_and_the_run_goes_on(
    memory, gateway, prompts, folder, settings, learner
):
    short = settings.model_copy(update={"start_timeout_s": 0.05})
    slow = MemoryPass(gateway, prompts, memory.turns, memory.kv, folder, short, owner(), "Jarvis")
    gateway.script("memory", [Hold()])
    await slow.catch_up()
    [task] = list(slow._tasks)
    assert not task.done()
    await gateway.sessions[0].interrupt()
    await task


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
    assert message.endswith("Alex: No, open with Ben's first name.")
