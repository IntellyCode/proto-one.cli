from jarvis.contracts.records import ClaudeSession


def test_line_names_the_wait_reason(session):
    waiting = ClaudeSession(**session.model_dump() | {"status": "waiting", "waiting_for": "Bash"})

    assert waiting.line() == "s1-60 (025775a3) waiting for Bash in my.project"
