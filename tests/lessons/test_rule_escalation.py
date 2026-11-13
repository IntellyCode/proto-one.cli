from jarvis.lessons.rule_escalation import RuleEscalation


def test_a_rule_escalation_names_the_item_and_its_question():
    item = RuleEscalation.model_validate(
        {
            "item": "G-2",
            "question": "Do these observations ask for opposite things?",
            "reason": "Overlapping scopes.",
        }
    )
    assert (item.item, item.question) == (
        "G-2",
        "Do these observations ask for opposite things?",
    )
    assert item.reason == "Overlapping scopes."
