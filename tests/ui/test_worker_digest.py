import pytest

from jarvis.contracts import WorkerStream
from jarvis.ui.worker_digest import WorkerDigest
from tests.contracts.samples import TS


def entry(kind: str, text: str, seq: int) -> WorkerStream:
    return WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=seq, kind=kind, text=text)


def test_the_digest_is_empty_before_any_entry():
    assert WorkerDigest().text() == ""


def test_the_digest_holds_the_latest_text_and_the_steps_since_in_plain_words():
    digest = WorkerDigest()
    for item in [
        entry("prompt", "brief", 1),
        entry("text", "I read the grant notes first.", 2),
        entry("call", "Read /notes/grant.md", 3),
        entry("result", "Read: 1\tx", 4),
        entry("call", "WebSearch grant deadlines", 5),
    ]:
        digest.add(item)
    assert digest.text() == (
        "I read the grant notes first. Now reading grant.md, then searching the web for "
        "grant deadlines."
    )


def test_steps_alone_make_a_capitalised_sentence():
    digest = WorkerDigest()
    digest.add(entry("call", "Read /notes/grant.md", 1))
    assert digest.text() == "Reading grant.md."


def test_a_new_text_clears_the_steps():
    digest = WorkerDigest()
    for item in [
        entry("text", "Old.", 1),
        entry("call", "Read /a", 2),
        entry("text", "Now the budget.", 3),
    ]:
        digest.add(item)
    assert digest.text() == "Now the budget."


def test_only_the_latest_three_steps_show():
    digest = WorkerDigest()
    for seq, name in enumerate(["a.md", "b.md", "c.md", "d.md", "e.md"], 1):
        digest.add(entry("call", f"Read /x/{name}", seq))
    assert digest.text() == "Reading c.md, then reading d.md, then reading e.md."


@pytest.mark.parametrize(
    ("step", "phrase"),
    [
        ("Bash git status --short", "Running a command."),
        ("Grep budget in /notes", "Searching for budget."),
        ("Grep foo\\|bar in .", "Searching the files."),
        ("Glob **/*.md", "Listing files."),
        ("WebFetch https://example.org/a/b?q=1", "Opening example.org."),
        ("Edit /a/b/plan.md", "Editing plan.md."),
        ('mcp__wiki__find_page {"query": "x"}', "Using find page."),
    ],
)
def test_every_tool_step_becomes_a_plain_phrase_without_paths_or_json(step: str, phrase: str):
    digest = WorkerDigest()
    digest.add(entry("call", step, 1))
    assert digest.text() == phrase


def test_a_waiting_question_is_the_sentence_until_the_next_prompt():
    digest = WorkerDigest()
    digest.add(entry("question", "Which year?", 1))
    assert digest.text() == "Waiting for an answer: Which year?"
    digest.add(entry("prompt", "[Jarvis] The answer to your question: 2024", 2))
    digest.add(entry("call", "Read /a/b.md", 3))
    assert digest.text() == "Reading b.md."
