from jarvis.sdk.tool_outcome import ToolOutcome


def test_a_tool_outcome_holds_its_call_text_and_error_flag():
    outcome = ToolOutcome(tool_use_id="t1", text="1\tline 1", is_error=False)
    assert (outcome.tool_use_id, outcome.text, outcome.is_error) == ("t1", "1\tline 1", False)
