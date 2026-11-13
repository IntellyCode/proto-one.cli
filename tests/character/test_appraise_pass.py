import pytest

from jarvis.character.appraise_pass import AppraisePass
from jarvis.character.concern_list import ConcernList
from jarvis.contracts import TurnSignal
from tests.character.samples import draft, reply, seed_turns, trait, turn
from tests.contracts.samples import WORKER_TASK_RECORD
from tests.fakes.owner import owner

TURNS = [
    turn("T-1", "C-1", 1_000.0, "What is the weakest link in this political risk claim?",
         speaker="user"),
    turn("T-2", "C-1", 1_010.0, "Both pages rest on one missing assumption: election timing.",
         speaker="assistant"),
    turn("T-3", "C-1", 1_020.0, "Great, that's exactly it.", speaker="user"),
    turn("T-4", "C-1", 1_030.0, "The appendix is longer than the paper.", speaker="assistant"),
    turn("T-5", "C-1", 1_040.0, "Tell me more about the timing.", speaker="user"),
]


@pytest.fixture
def appraiser(store, gateway, prompts, core, config, clock) -> AppraisePass:
    concerns = ConcernList(core, store.personality, owner())
    return AppraisePass(store, gateway, prompts, concerns, owner(), config, clock)


async def setup(store):
    await seed_turns(store, TURNS)
    await store.personality.append_signals(
        [TurnSignal(turn_id="T-3", signal="praise", confidence=1.0, detector="text_cues",
                    ts=1_021.0)]
    )
    await store.personality.upsert_traits([trait("TR-1", "taste_ideas", "I like one idea.", 1.0)])
    await store.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={"task_id": "K-1", "conversation_id": "C-1", "status": "done",
                    "speech": "Election timing explains both spreads.", "finished_ts": 1_035.0}
        )
    )


async def test_weights_follow_signals_self_lines_and_tasks(appraiser, store, gateway, config):
    await setup(store)
    gateway.script(
        "personality",
        reply(
            {
                "appraisals": [
                    draft("T-2", quote="one missing assumption"),
                    draft("T-4", salience=1, feeling="amusement",
                          humour_type="understatement",
                          bearing=[{"family": "humour_finds_funny", "trait_id": "TR-1",
                                    "direction": "toward understatement", "sign": 1}]),
                    draft("T-1", salience=2,
                          bearing=[{"family": "taste_ideas", "trait_id": "TR-1",
                                    "direction": "one idea", "sign": -1}]),
                    draft("K-1", quote="Election timing explains"),
                ]
            }
        ),
    )
    stored = await appraiser.run("C-1")
    assert [(a.source_ref, a.source_kind, a.weight) for a in stored] == [
        ("T-2", "conversation", 1.0 * 1.5),
        ("T-4", "conversation", 0.2 * 0.5),
        ("T-1", "conversation", 0.5 * 1.0),
        ("K-1", "worker_result", 0.4 * 1.5),
    ]
    assert stored[0].signal_ids == ["T-3:praise"]
    assert stored[1].bearing[0]["humour_type"] == "understatement"
    assert stored[1].bearing[0]["trait_id"] is None
    assert stored[2].bearing[0]["trait_id"] == "TR-1"
    assert await store.personality.appraisals(0.0) == stored
    [opened] = gateway.opens
    assert (opened["role"], opened["effort"], opened["max_budget_usd"]) == (
        "personality", "low", config.character.appraise_budget_usd
    )
    prompt = gateway.sessions[0].prompts[0]
    assert (
        "[Person: Denis]: [T-3] Great, that's exactly it.\n[Context]: Turn T-3: signals praise."
    ) in prompt
    assert "K-commit-1:" in prompt and "My trait [TR-1], taste_ideas" in prompt
    assert "[Task]: [K-1] finished." in prompt


async def test_invalid_drafts_drop_and_at_most_six_stay(appraiser, store, gateway):
    await setup(store)
    valid = [draft("T-5") for _ in range(7)]
    invalid = [
        draft("T-404"),
        draft("T-2", quote="a sentence nobody said"),
        draft("T-2", salience=5),
        draft("T-2", concern_ids=["K-unknown"]),
    ]
    gateway.script("personality", reply({"appraisals": invalid + valid}))
    stored = await appraiser.run("C-1")
    assert len(stored) == 6
    assert {a.source_ref for a in stored} == {"T-5"}


LONG_QUOTE = "The argument holds. " * 20


async def test_a_long_quote_is_stored_whole(appraiser, store, gateway):
    await seed_turns(
        store,
        [turn("T-1", "C-9", 2_000.0, f"Before. {LONG_QUOTE}After.", speaker="user")],
    )
    gateway.script("personality", reply({"appraisals": [draft("T-1", quote=LONG_QUOTE)]}))
    [stored] = await appraiser.run("C-9")
    assert len(LONG_QUOTE) == 400
    assert stored.quote == LONG_QUOTE


async def test_an_appraised_conversation_is_skipped(appraiser, store, gateway):
    await setup(store)
    gateway.script("personality", reply({"appraisals": [draft("T-5")]}))
    assert len(await appraiser.run("C-1")) == 1
    assert await appraiser.run("C-1") == []
    assert len(gateway.opens) == 1


async def test_the_appraisal_prompt_and_options_are_todays(
    appraiser, store, gateway, config, prompts, core
):
    await seed_turns(store, PLAY_ALONG_TURNS)
    await store.personality.append_signals(
        [TurnSignal(turn_id="T-3", signal="praise", confidence=1.0, detector="text_cues",
                    ts=1_021.0)]
    )
    await store.personality.upsert_traits([trait("TR-1", "taste_ideas", "I like one idea.", 1.0)])
    gateway.script("personality", reply({"appraisals": []}))
    await appraiser.run("C-1")
    run = config.paths.data_dir / "run"
    [opened] = gateway.opens
    assert opened == {
        "role": "personality",
        "effort": "low",
        "job_id": "C-1",
        "system_prompt": run / "prompts" / "personality_appraise.md",
        "cwd": run / "personality",
        "max_budget_usd": 0.5,
    }
    assert opened["system_prompt"].read_text() == prompts.text("personality_appraise")
    concerns = await ConcernList(core, store.personality, owner()).render()
    assert gateway.sessions[0].prompts == [
        f"[Context]: My concerns:\n{concerns}\n"
        "[Context]: My trait [TR-1], taste_ideas (active, strength 0.50): I like one idea.\n"
        "[Person: Denis]: [T-1] Tell me about Knightian uncertainty.\n"
        "[Said aloud]: [T-2] It is the uncertainty you cannot put a number on, unlike a coin.\n"
        "[Context]: Turn T-2: humour attempt understatement (unlabelled).\n"
        "[Person: Denis]: [T-3] So it is the uncertainty you cannot put a number on, but for a "
        "prior?\n"
        "[Context]: Turn T-3: signals praise."
    ]


PLAY_ALONG_TURNS = [
    turn("T-1", "C-1", 1_000.0, "Tell me about Knightian uncertainty.", speaker="user"),
    turn("T-2", "C-1", 1_010.0,
         "It is the uncertainty you cannot put a number on, unlike a coin.", speaker="assistant",
         humour_types=["understatement"]),
    turn("T-3", "C-1", 1_020.0,
         "So it is the uncertainty you cannot put a number on, but for a prior?", speaker="user"),
]


async def test_plays_along_ids_from_the_appraisal_land(appraiser, store, gateway):
    await seed_turns(store, PLAY_ALONG_TURNS)
    await store.personality.label_attempts("T-2", "neutral")
    gateway.script("personality", reply({"appraisals": [], "plays_along": ["T-2", "T-9"]}))
    assert await appraiser.run("C-1") == []
    [attempt] = await store.personality.attempts(["T-2"])
    assert attempt.outcome == "landed"
    assert await store.personality.attempts(["T-9"]) == []


async def test_one_query_per_appraisal(appraiser, store, gateway):
    await seed_turns(store, PLAY_ALONG_TURNS)
    gateway.script("personality", reply({"appraisals": []}))
    await appraiser.run("C-1")
    assert [opened["role"] for opened in gateway.opens] == ["personality"]
    [attempt] = await store.personality.attempts(["T-2"])
    assert attempt.outcome is None


async def test_off_record_turns_are_not_appraised(appraiser, store, gateway):
    await seed_turns(
        store,
        [
            turn("T-1", "C-1", 1_000.0, "My safe code is 4417.", speaker="user",
                 off_record=True),
            turn("T-2", "C-1", 1_010.0, "What is the weakest link?", speaker="user"),
            turn("T-3", "C-1", 1_020.0, "One missing assumption.", speaker="assistant"),
        ],
    )
    gateway.script("personality", reply({"appraisals": []}))
    await appraiser.run("C-1")
    [opened] = gateway.opens
    assert opened["role"] == "personality"
    prompt = gateway.sessions[0].prompts[0]
    assert "safe code is 4417" not in prompt
    assert "[T-2] What is the weakest link?" in prompt


async def test_a_named_attempt_with_a_label_keeps_it(appraiser, store, gateway):
    await seed_turns(store, PLAY_ALONG_TURNS)
    await store.personality.label_attempts("T-2", "missed")
    gateway.script("personality", reply({"appraisals": [], "plays_along": ["T-2"]}))
    await appraiser.run("C-1")
    [attempt] = await store.personality.attempts(["T-2"])
    assert attempt.outcome == "missed"


async def test_a_named_attempt_without_a_later_user_turn_stays_unlabelled(
    appraiser, store, gateway
):
    await seed_turns(store, PLAY_ALONG_TURNS[:2])
    gateway.script("personality", reply({"appraisals": [], "plays_along": ["T-2"]}))
    await appraiser.run("C-1")
    [attempt] = await store.personality.attempts(["T-2"])
    assert attempt.outcome is None


async def test_an_unnamed_neutral_attempt_stays_neutral(appraiser, store, gateway):
    await seed_turns(store, PLAY_ALONG_TURNS)
    await store.personality.label_attempts("T-2", "neutral")
    gateway.script("personality", reply({"appraisals": [], "plays_along": []}))
    await appraiser.run("C-1")
    [attempt] = await store.personality.attempts(["T-2"])
    assert attempt.outcome == "neutral"
