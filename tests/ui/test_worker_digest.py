from jarvis.contracts import WorkerStream
from jarvis.ui.worker_digest import DIGEST_CHARS, WorkerDigest
from tests.contracts.samples import TS


def entry(kind: str, text: str, seq: int) -> WorkerStream:
    return WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=seq, kind=kind, text=text)


def test_the_digest_is_empty_before_any_entry():
    assert WorkerDigest().text() == ""


def test_the_digest_holds_the_latest_text_and_the_steps_since():
    digest = WorkerDigest()
    for item in [
        entry("prompt", "brief", 1),
        entry("text", "I read the grant notes first.", 2),
        entry("call", "Read /notes/grant.md", 3),
        entry("result", "Read: 1\tx", 4),
        entry("call", "Grep budget in /notes", 5),
    ]:
        digest.add(item)
    assert digest.text() == (
        "I read the grant notes first. · Read /notes/grant.md → Grep budget in /notes"
    )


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
    for seq in range(1, 6):
        digest.add(entry("call", f"c{seq}", seq))
    assert digest.text() == "c3 → c4 → c5"


def test_a_long_text_shows_its_end_from_a_word_start():
    digest = WorkerDigest()
    digest.add(entry("text", " ".join(f"word{i}" for i in range(400)), 1))
    text = digest.text()
    assert text.startswith("…word")
    assert text.endswith("word399")
    assert len(text) <= DIGEST_CHARS + 1


def test_a_long_text_without_spaces_shows_its_last_characters():
    digest = WorkerDigest()
    digest.add(entry("text", "x" * 1000, 1))
    assert digest.text() == "…" + "x" * 280


def test_a_waiting_question_is_the_paragraph_until_the_next_prompt():
    digest = WorkerDigest()
    digest.add(entry("question", "Which year?", 1))
    assert digest.text() == "Waits on an answer: Which year?"
    digest.add(entry("prompt", "[Jarvis] The answer to your question: 2024", 2))
    digest.add(entry("call", "Read /a", 3))
    assert digest.text() == "Read /a"
