from jarvis.lessons.principle_text import PrincipleText


def test_a_principle_text_carries_the_rule_its_wording_and_the_reason():
    text = PrincipleText.model_validate(
        {
            "rule_id": "M-1",
            "text": "Lead with the figure; the explanation follows.",
            "rule_reason": "the figure is what he reads first",
        }
    )
    assert (text.rule_id, text.text) == ("M-1", "Lead with the figure; the explanation follows.")
    assert text.rule_reason == "the figure is what he reads first"
