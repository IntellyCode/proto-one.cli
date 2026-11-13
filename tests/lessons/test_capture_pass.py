from jarvis.contracts import MemoryOp, Person, Thought
from jarvis.lessons.capture_pass import CapturePass
from tests.fakes.owner import owner
from tests.lessons.samples import capture, observation
from tests.memory.samples import turn
from tests.sleep.samples import reply, seed


def rule_op(text: str) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind="preference",
        target_id=None,
        text=text,
        attrs={"stage": "candidate", "about": "style", "scope_tags": ["voice"]},
        importance=0.8,
        confidence=0.8,
        scope=None,
    )


def thought(thought_id: str, conversation_id: str, **fields) -> Thought:
    return Thought(
        **{
            "thought_id": thought_id,
            "conversation_id": conversation_id,
            "level": "second",
            "text": "The paper is from 2019.",
            "grounds": None,
            "as_of_turn_id": "T-1",
            "fate": "queued",
            "created_ts": 1_000.0,
            **fields,
        }
    )


async def test_prompt_lists_rules_and_transcript_with_injected_rule_ids(
    gateway, store, config
):
    [rule_id] = await store.memories.apply(
        [rule_op("End the answer when its content is done.")], "lessons", "S-0"
    )
    await seed(
        store,
        [
            turn("T-1", "C-1", 1_000.0, "Two urns. So, in short, two.", speaker="assistant",
                 injected_ids=[rule_id, "M-stance"]),
            turn("T-2", "C-1", 1_010.0, "You're doing it again.", speaker="user",
                 injected_ids=[rule_id]),
        ],
    )
    payload = capture(observations=[observation("You're doing it again.", "T-2")])
    gateway.script("lessons", reply(payload, cost_usd=0.02))
    result, run = await CapturePass(gateway, store, owner(), config).run("C-1", [])
    [prompt] = gateway.sessions[0].prompts
    assert prompt == (
        "Active rules:\n"
        f"[{rule_id}] candidate preference, about style, scope voice: "
        "End the answer when its content is done.\n\n"
        "Thoughts System 2 passed:\nnone\n\n"
        "Notes Denis asked Jarvis to keep:\nnone\n\n"
        "Transcript:\n"
        "[Said aloud]: [T-1] Two urns. So, in short, two.\n"
        f"    rules in context: {rule_id}\n"
        "[Person: Denis]: [T-2] You're doing it again."
    )
    assert result.observations[0].quote == "You're doing it again."
    assert run.cost_usd == 0.02


async def test_prompt_lists_thoughts_with_their_fate_and_marks_the_turns_that_held_them(
    gateway, store, config
):
    await seed(
        store,
        [
            turn("T-1", "C-1", 1_000.0, "The paper is from 2019.", speaker="assistant",
                 injected_ids=["R-1", "M-other"]),
            turn("T-2", "C-1", 1_010.0, "Why mention that?", speaker="user"),
            turn("T-3", "C-1", 1_020.0, "It came up earlier.", speaker="assistant"),
        ],
    )
    await store.thoughts.add(thought("R-1", "C-1", grounds="the wiki page dates it 2019"))
    await store.thoughts.add(thought("R-2", "C-1", level="background", grounds=None))
    await store.thoughts.set_fate("R-1", "voiced", 1_001.0, "T-1")
    gateway.script("lessons", reply(capture()))
    await CapturePass(gateway, store, owner(), config).run("C-1", [])
    [prompt] = gateway.sessions[0].prompts
    assert (
        "Thoughts System 2 passed:\n"
        "[R-1] second, voiced in turn T-1: The paper is from 2019. "
        "(grounds: the wiki page dates it 2019)\n"
        "[R-2] background, queued: The paper is from 2019.\n\n"
    ) in prompt
    assert prompt.endswith(
        "[Said aloud]: [T-1] The paper is from 2019.\n"
        "    thoughts in context: R-1\n"
        "[Person: Denis]: [T-2] Why mention that?\n"
        "[Said aloud]: [T-3] It came up earlier."
    )


async def test_transcript_holds_the_owners_turns_and_the_replies_to_the_owner(
    gateway, store, config
):
    await store.persons.add(
        Person(person_id="P-colleague", name="Viktor", guest_number=None, created_ts=1.0,
               last_spoken_ts=None)
    )
    await seed(
        store,
        [
            turn("T-1", "C-1", 1_000.0, "Keep it short.", speaker="user"),
            turn("T-2", "C-1", 1_010.0, "Understood.", speaker="assistant", addressee_id="owner"),
            turn("T-3", "C-1", 1_020.0, "Talk more slowly.", speaker="user",
                 person_id="P-colleague"),
            turn("T-4", "C-1", 1_030.0, "Slower now.", speaker="assistant",
                 addressee_id="P-colleague"),
        ],
    )
    gateway.script("lessons", reply(capture()))
    await CapturePass(gateway, store, owner(), config).run("C-1", [])
    [prompt] = gateway.sessions[0].prompts
    assert prompt.endswith(
        "[Person: Denis]: [T-1] Keep it short.\n[Said aloud]: [T-2] Understood."
    )


async def test_options_match_the_lessons_role(gateway, store, config):
    await seed(store, [turn("T-1", "C-1", 1_000.0, "Hello.", speaker="user")])
    gateway.script("lessons", reply(capture()))
    await CapturePass(gateway, store, owner(), config).run("C-1", [])
    system_prompt = (config.paths.data_dir / "run" / "prompts" / "lessons_capture.md").absolute()
    assert "{owner}" not in system_prompt.read_text()
    assert gateway.opens == [
        {
            "role": "lessons",
            "effort": "low",
            "job_id": "C-1",
            "system_prompt": system_prompt,
            "cwd": (config.paths.data_dir / "run" / "lessons").resolve(),
            "max_budget_usd": config.lessons.capture_budget_usd,
        }
    ]
    assert "Active rules:\nnone" in gateway.sessions[0].prompts[0]
    assert gateway.sessions[0].closed
    assert config.claude.roles["lessons"] == "sonnet"


async def test_off_record_turns_reach_no_observation(gateway, store, config):
    await seed(
        store,
        [
            turn("T-1", "C-1", 1_000.0, "My safe code is 4417.", speaker="user",
                 off_record=True),
            turn("T-2", "C-1", 1_010.0, "Keep it short.", speaker="user"),
        ],
    )
    gateway.script("lessons", reply(capture()))
    await CapturePass(gateway, store, owner(), config).run("C-1", [])
    [prompt] = gateway.sessions[0].prompts
    assert "safe code is 4417" not in prompt
    assert "[Person: Denis]: [T-2] Keep it short." in prompt


async def test_capture_pass_asks_with_todays_options(gateway, store, config, tmp_path):
    [rule_id] = await store.memories.apply(
        [rule_op("End the answer when its content is done.")], "lessons", "S-0"
    )
    await seed(
        store,
        [
            turn("T-1", "C-1", 1_000.0, "Two urns.", speaker="assistant", injected_ids=[rule_id]),
            turn("T-2", "C-1", 1_010.0, "Keep it short.", speaker="user"),
        ],
    )
    gateway.script("lessons", reply(capture()))
    await CapturePass(gateway, store, owner(), config).run("C-1", [])
    assert gateway.opens[0] == {
        "role": "lessons",
        "effort": "low",
        "job_id": "C-1",
        "system_prompt": tmp_path / "run" / "prompts" / "lessons_capture.md",
        "cwd": tmp_path / "run" / "lessons",
        "max_budget_usd": 0.5,
    }
    assert gateway.sessions[0].prompts == [
        f"Active rules:\n[{rule_id}] candidate preference, about style, scope voice: "
        "End the answer when its content is done.\n\n"
        "Thoughts System 2 passed:\nnone\n\n"
        "Notes Denis asked Jarvis to keep:\nnone\n\n"
        "Transcript:\n[Said aloud]: [T-1] Two urns.\n"
        f"    rules in context: {rule_id}\n"
        "[Person: Denis]: [T-2] Keep it short."
    ]
