import json

import pytest

from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_transcript import SessionTranscript


def _write(transcript, session, lines):
    path = transcript.path(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n")


def _assistant(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def test_path_maps_every_non_alphanumeric_character_to_a_dash(tmp_path, session):
    path = SessionTranscript(tmp_path).path(session)

    assert path == tmp_path / "-work-my-project" / f"{session.session_id}.jsonl"


def test_final_report_is_the_last_turns_text(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    _write(
        transcript,
        session,
        [
            {"type": "queue-operation", "operation": "enqueue"},
            {"type": "user", "message": {"role": "user", "content": "first"}},
            _assistant("old answer"),
            {"type": "system", "subtype": "turn_duration"},
            {"type": "user", "message": {"role": "user", "content": "second"}},
            _assistant("looking"),
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
            _assistant("the result"),
            {"type": "system", "subtype": "turn_duration"},
        ],
    )

    assert transcript.final_report(session) == "looking\n\nthe result"


def test_final_report_of_an_interrupted_orchestrator_turn_skips_sidechain_and_tool_lines(
    tmp_path, session
):
    transcript = SessionTranscript(tmp_path)
    prompt = {"type": "user", "origin": {"kind": "human"}, "message": {"content": "go"}}
    interrupt = {"type": "user", "message": {"content": [{"type": "text", "text": "[x]"}]}}
    _write(
        transcript,
        session,
        [
            prompt,
            {"type": "assistant", "message": {"content": [{"type": "thinking"}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
            {"type": "assistant", "isSidechain": True, **_assistant("subagent chatter")},
            interrupt,
        ],
    )

    assert transcript.final_report(session) == ""
    assert transcript.final_report_id(session) == ""

    with transcript.path(session).open("a") as file:
        file.write(json.dumps({"uuid": "u9", **_assistant("To your questions: yes.")}) + "\n")
        file.write(json.dumps({"type": "system", "subtype": "turn_duration"}) + "\n")

    assert transcript.final_report(session) == "To your questions: yes."
    assert transcript.final_report_id(session) == "u9"


def test_final_report_is_the_newest_reply_when_an_empty_notification_turn_follows(
    tmp_path, session
):
    transcript = SessionTranscript(tmp_path)
    _write(
        transcript,
        session,
        [
            {"type": "user", "message": {"role": "user", "content": "go"}},
            {"uuid": "u1", **_assistant("the answer")},
            {"type": "system", "subtype": "turn_duration"},
            {"type": "user", "message": {"role": "user", "content": "<task-notification>"}},
        ],
    )

    assert transcript.final_report(session) == "the answer"
    assert transcript.final_report_id(session) == "u1"


def test_final_report_of_an_absent_transcript_is_empty(tmp_path, session):
    assert SessionTranscript(tmp_path).final_report(session) == ""


def test_a_malformed_entry_raises_with_file_and_line(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    _write(transcript, session, [{"type": "assistant", "message": {"text": "x"}}])

    with pytest.raises(SessionFormatError, match="line 1.*message.content"):
        transcript.final_report(session)


def test_final_report_finds_the_last_turn_beyond_the_first_block(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    filler = [_assistant("x" * 1000)] * 200
    _write(
        transcript,
        session,
        [
            {"type": "user", "message": {"role": "user", "content": "old"}},
            *filler,
            {"type": "user", "message": {"role": "user", "content": "new"}},
            _assistant("tail answer"),
            {"type": "system", "subtype": "turn_duration"},
        ],
    )

    assert transcript.final_report(session) == "tail answer"


def _chat(transcript, session, count):
    lines = []
    for i in range(count):
        lines.append({"type": "user", "message": {"content": f"q{i}"}})
        lines.append(_assistant(f"a{i}"))
    _write(transcript, session, lines)


def test_an_offset_past_the_start_returns_no_messages(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    _chat(transcript, session, 5)
    assert transcript.recent_messages(session, 2, 12, False) == []
    assert len(transcript.recent_messages(session, 10, 8, False)) == 2


def test_first_messages_skips_a_half_written_last_line(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    _chat(transcript, session, 2)
    with transcript.path(session).open("a") as file:
        file.write('{"type": "assistant", "mess')
    assert len(transcript.first_messages(session, 10, 0)) == 4
