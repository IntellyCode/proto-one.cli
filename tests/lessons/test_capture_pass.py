from jarvis.contracts import MemoryOp, Person
from jarvis.lessons.capture_pass import CapturePass
from tests.fakes.owner import owner
from tests.lessons.samples import capture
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
