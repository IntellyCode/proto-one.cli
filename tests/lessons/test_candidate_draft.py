from jarvis.lessons.candidate_draft import CandidateDraft


def test_a_candidate_draft_carries_the_group_judgement_and_its_reason():
    draft = CandidateDraft.model_validate(
        {
            "group": "G-1",
            "same_rule": True,
            "text": "Answer with the figure first.",
            "rule_reason": "he asks for the figure first",
            "reason": "one standing wish",
        }
    )
    assert (draft.group, draft.text) == ("G-1", "Answer with the figure first.")
    assert (draft.same_rule, draft.rule_reason) == (True, "he asks for the figure first")
