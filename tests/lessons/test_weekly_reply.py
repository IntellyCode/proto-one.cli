from jarvis.lessons.weekly_reply import WeeklyReply


def test_a_weekly_reply_reads_its_decisions_and_defaults_the_escalations():
    reply = WeeklyReply.model_validate(
        {
            "decisions": [
                {
                    "op": "reword",
                    "rule_ids": ["M-1"],
                    "texts": ["Lead with the figure."],
                    "reason": "his words ask for the figure first",
                }
            ]
        }
    )
    assert [(decision.op, decision.texts) for decision in reply.decisions] == [
        ("reword", ["Lead with the figure."])
    ]
    assert reply.escalate == []
