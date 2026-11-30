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


def test_holds_jarvis_message_reads_the_origin_of_the_last_prompt(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    origin = {"kind": "peer", "from": "jarvis"}
    peer = {"type": "user", "origin": origin, "message": {"content": "x"}}
    typed = {"type": "user", "origin": {"kind": "human"}, "message": {"content": "y"}}
    _write(transcript, session, [peer, {"type": "assistant", **_assistant("a")}])
    assert transcript.holds_jarvis_message(session)

    _write(transcript, session, [peer, typed, {"type": "assistant", **_assistant("b")}])
    assert not transcript.holds_jarvis_message(session)


def _background_turn():
    opener = {
        "type": "user",
        "origin": {"kind": "peer", "from": "a27b49c509b820fa3"},
        "message": {"content": "Another Claude session sent a message: report"},
    }
    return [opener, {"type": "attachment", "attachment": {"type": "deferred_tools_record"}}]


def test_a_jarvis_message_injected_mid_turn_counts_and_the_turn_end_carries_the_report(
    tmp_path, session
):
    transcript = SessionTranscript(tmp_path)
    injected = {
        "type": "attachment",
        "uuid": "u1",
        "attachment": {
            "type": "queued_command",
            "prompt": "reply ECHO. - Jarvis",
            "origin": {"kind": "peer", "from": "jarvis"},
        },
    }
    lines = [*_background_turn(), injected, {"type": "assistant", **_assistant("ECHO")}]
    _write(transcript, session, lines)
    assert transcript.holds_jarvis_message(session)
    assert not transcript.turn_ended(session)

    _write(transcript, session, [*lines, {"type": "system", "subtype": "turn_duration"}])
    assert transcript.holds_jarvis_message(session)
    assert transcript.turn_ended(session)
    assert transcript.final_report(session) == "ECHO"


def test_a_turn_without_a_jarvis_message_does_not_count(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    other = {"type": "attachment", "attachment": {"origin": {"kind": "peer", "from": "a9"}}}
    lines = [*_background_turn(), other, {"type": "assistant", **_assistant("done")}]
    _write(transcript, session, [*lines, {"type": "system", "subtype": "turn_duration"}])

    assert transcript.turn_ended(session)
    assert not transcript.holds_jarvis_message(session)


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


def _peer(sender, text, uuid=None):
    return {
        "type": "user",
        "uuid": uuid,
        "isMeta": True,
        "origin": {"kind": "peer", "from": sender},
        "message": {"content": text},
    }


def _said(text, uuid):
    content = [{"type": "text", "text": text}]
    return {"type": "assistant", "uuid": uuid, "message": {"content": content}}


def test_jarvis_turn_is_found_past_the_turns_peers_and_notifications_start(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    _write(
        transcript,
        session,
        [
            _peer("jarvis", "five points"),
            _said("Answers for Jarvis.", "a1"),
            {"type": "system", "subtype": "turn_duration"},
            _peer("agent-7", "agent report"),
            _said("Noted the agent.", "a2"),
            {"type": "system", "subtype": "turn_duration"},
            {
                "type": "user",
                "origin": {"kind": "task-notification"},
                "message": {"content": "<task-notification>"},
            },
            _said("Waiting.", "a3"),
            {"type": "system", "subtype": "turn_duration"},
        ],
    )

    turn = transcript.jarvis_turn(session)

    assert turn is not None
    assert (turn.report, turn.report_id, turn.ended, turn.owner_after) == (
        "Answers for Jarvis.",
        "a1",
        True,
        False,
    )


def test_a_turn_the_owner_typed_after_jarvis_turn_marks_owner_after(tmp_path, session):
    transcript = SessionTranscript(tmp_path)
    _write(
        transcript,
        session,
        [
            _peer("jarvis", "hi"),
            _said("Hello.", "a1"),
            {"type": "system", "subtype": "turn_duration"},
            {"type": "user", "message": {"role": "user", "content": "typed"}},
            _said("Typed answer.", "a2"),
        ],
    )

    turn = transcript.jarvis_turn(session)

    assert turn is not None and turn.owner_after
    assert transcript.jarvis_turn(session.model_copy(update={"session_id": "none"})) is None
