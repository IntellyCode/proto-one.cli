from jarvis.ui.tool_frame import look


def test_an_agent_start_call_reads_its_core_and_title():
    args = '{"task": "x", "title": "Tea prices", "name": "tea-run"}'
    assert look("agent_start · Core 1", args, "runs")[0] == "Core 1 · Tea prices"


def test_an_agent_start_call_without_a_title_reads_the_humanised_name():
    assert look("agent_start · Core 1", '{"task": "x", "name": "tea-run"}', "runs")[0] == (
        "Core 1 · Tea run"
    )
