from jarvis.character.revision_verifier import RevisionVerifier
from tests.character.samples import reply


async def test_verdicts_follow_revision_order_and_a_missing_one_fails(gateway, prompts):
    gateway.script(
        "verifier",
        reply({"verdicts": [{"index": 1, "supported": True, "evidence": "one assumption"}]}),
    )
    verdicts = await RevisionVerifier(gateway, prompts, 0.5).verify(
        ["I agree with Denis.", "I like one idea."],
        ["  [A-1] quote", "  [A-2] quote"],
        "## Commitments\n2. I change my mind for evidence.",
        "J-1",
    )
    assert [(v.index, v.supported) for v in verdicts] == [(0, False), (1, True)]
    [opened] = gateway.opens
    assert (opened["role"], opened["effort"], opened["max_turns"]) == ("verifier", "low", 1)
    assert opened["max_budget_usd"] == 0.5
    prompt = gateway.sessions[0].prompts[0]
    assert "[0] I agree with Denis.\n    cited appraisals:\n  [A-1] quote" in prompt
    assert prompt.startswith("Constitution:\n## Commitments")


async def test_no_revision_makes_no_query(gateway, prompts):
    assert await RevisionVerifier(gateway, prompts, 0.5).verify([], [], "", "J-1") == []
    assert gateway.opens == []
