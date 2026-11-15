from jarvis.sdk.tool_call import ToolCall
from jarvis.workers.step_line import StepLine


def test_read_names_the_file():
    call = ToolCall(name="Read", input={"file_path": "/notes/a.md"})
    assert StepLine.of(call) == "Read /notes/a.md"


def test_bash_names_the_command():
    call = ToolCall(name="Bash", input={"command": "uv run pytest -q"})
    assert StepLine.of(call) == "Bash uv run pytest -q"


def test_grep_names_the_pattern_and_the_path():
    call = ToolCall(name="Grep", input={"pattern": "HERON", "path": "/notes"})
    assert StepLine.of(call) == "Grep HERON in /notes"


def test_glob_names_the_pattern():
    call = ToolCall(name="Glob", input={"pattern": "**/*.md"})
    assert StepLine.of(call) == "Glob **/*.md"


def test_web_fetch_names_the_url():
    call = ToolCall(name="WebFetch", input={"url": "https://example.org/page"})
    assert StepLine.of(call) == "WebFetch https://example.org/page"
