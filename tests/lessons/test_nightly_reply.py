from jarvis.lessons.nightly_reply import NightlyReply


def test_a_nightly_reply_reads_its_blocks_and_defaults_the_escalations():
    reply = NightlyReply.model_validate(
        {
            "candidates": [
                {
                    "group": "G-1",
                    "same_rule": False,
                    "text": None,
                    "rule_reason": None,
                    "reason": "two wishes",
                }
            ],
            "principles": [{"rule_id": "M-1", "text": "Be brief.", "rule_reason": "time"}],
        }
    )
    assert [candidate.group for candidate in reply.candidates] == ["G-1"]
    assert [principle.rule_id for principle in reply.principles] == ["M-1"]
    assert reply.escalate == []
