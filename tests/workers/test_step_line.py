import json

from jarvis.sdk.tool_call import ToolCall
from jarvis.workers.step_line import StepLine


def test_read_names_the_file():
    call = ToolCall(name="Read", input={"file_path": "/notes/a.md"})
    assert StepLine.of(call) == "Read /notes/a.md"


def test_edit_names_the_file():
    call = ToolCall(name="Edit", input={"file_path": "/notes/a.md"})
    assert StepLine.of(call) == "Edit /notes/a.md"


def test_write_names_the_file():
    call = ToolCall(name="Write", input={"file_path": "/notes/a.md"})
    assert StepLine.of(call) == "Write /notes/a.md"


def test_bash_names_the_command():
    call = ToolCall(name="Bash", input={"command": "uv run pytest -q"})
    assert StepLine.of(call) == "Bash uv run pytest -q"


def test_grep_names_the_pattern_and_the_path():
    call = ToolCall(name="Grep", input={"pattern": "HERON", "path": "/notes"})
    assert StepLine.of(call) == "Grep HERON in /notes"


def test_grep_without_a_path_reads_the_current_folder():
    call = ToolCall(name="Grep", input={"pattern": "HERON"})
    assert StepLine.of(call) == "Grep HERON in ."


def test_glob_names_the_pattern():
    call = ToolCall(name="Glob", input={"pattern": "**/*.md"})
    assert StepLine.of(call) == "Glob **/*.md"


def test_web_fetch_names_the_url():
    call = ToolCall(name="WebFetch", input={"url": "https://example.org/page"})
    assert StepLine.of(call) == "WebFetch https://example.org/page"


def test_web_search_names_the_query():
    call = ToolCall(name="WebSearch", input={"query": "ambiguity aversion"})
    assert StepLine.of(call) == "WebSearch ambiguity aversion"


def test_another_tool_keeps_its_whole_input_sorted():
    call = ToolCall(name="Task", input={"prompt": "read", "description": "A task"})
    assert StepLine.of(call) == f"Task {json.dumps(call.input, sort_keys=True)}"


def test_a_long_command_is_kept_whole():
    command = "x" * 5_000
    call = ToolCall(name="Bash", input={"command": command})
    assert StepLine.of(call) == f"Bash {command}"
