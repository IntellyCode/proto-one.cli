from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.workers.result_line import ResultLine


def test_a_short_result_shows_whole():
    outcome = ToolOutcome(tool_use_id="t", text="1\tline 1\n2\tline 2", is_error=False)
    assert ResultLine.of("Read", outcome) == "Read: 1\tline 1\n2\tline 2"


def test_a_long_result_shows_six_lines_and_the_count():
    text = "\n".join(f"row {index}" for index in range(20))
    outcome = ToolOutcome(tool_use_id="t", text=text, is_error=False)
    lines = ResultLine.of("Read", outcome).splitlines()
    assert len(lines) == 7
    assert lines[-1] == "… 14 more lines"
