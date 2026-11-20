import json

import pytest

from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_transcript import SessionTranscript


def _write(transcript, session, lines):
    path = transcript.path(session)
    path.parent.mkdir(parents=True)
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
