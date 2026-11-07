from jarvis.contracts import MemoryOp
from jarvis.lessons.capture_pass import CapturePass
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
    result, run = await CapturePass(gateway, store, config).run("C-1", [])
    [prompt] = gateway.sessions[0].prompts
    assert prompt == (
        "Active rules:\n"
        f"[{rule_id}] candidate preference, about style, scope voice: "
        "End the answer when its content is done.\n\n"
        "Notes Denis asked Jarvis to keep:\nnone\n\n"
        "Transcript:\n"
        "[T-1] assistant: Two urns. So, in short, two.\n"
        f"    rules in context: {rule_id}\n"
        "[T-2] user: You're doing it again."
    )
    assert result.observations[0].quote == "You're doing it again."
    assert run.cost_usd == 0.02


async def test_options_match_the_lessons_role(gateway, store, config):
    await seed(store, [turn("T-1", "C-1", 1_000.0, "Hello.", speaker="user")])
    gateway.script("lessons", reply(capture()))
    await CapturePass(gateway, store, config).run("C-1", [])
    system_prompt = (config.paths.data_dir / "run" / "prompts" / "lessons_capture.md").absolute()
    assert "{owner}" not in system_prompt.read_text()
    assert gateway.opens == [
        {
            "role": "lessons",
            "effort": "low",
            "job_id": "C-1",
            "system_prompt": system_prompt,
            "cwd": (config.paths.data_dir / "run" / "lessons").resolve(),
            "max_turns": 1,
            "max_budget_usd": config.lessons.capture_budget_usd,
            "stateless": True,
        }
    ]
    assert "Active rules:\nnone" in gateway.sessions[0].prompts[0]
    assert gateway.sessions[0].closed
    assert config.claude.roles["lessons"] == "sonnet"
