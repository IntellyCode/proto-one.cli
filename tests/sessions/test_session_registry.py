import pytest

from jarvis.sessions.process_check import ProcessCheck
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_registry import SessionRegistry
from tests.sessions.conftest import entry, write_entry


async def test_list_holds_only_the_live_cli_session(tmp_path):
    write_entry(tmp_path, f"{entry()['pid']}.json", entry())
    write_entry(tmp_path, "1.json", entry(sessionId="sdk", entrypoint="sdk-py"))
    write_entry(tmp_path, "99999999.json", entry(sessionId="dead", pid=99999999))
    (tmp_path / "123.abc.key").write_text("secret")
    write_entry(tmp_path, "55 (conflicted copy).json", {"junk": True})

    sessions = await SessionRegistry(tmp_path, ProcessCheck()).list()

    assert [s.session_id for s in sessions] == ["025775a3-0000-4000-8000-000000000001"]
    assert sessions[0].line() == "s1-60 (025775a3) idle in jarvis"


async def test_a_pid_with_another_start_time_is_dead(tmp_path):
    data = entry(procStart="Mon Jan  1 00:00:00 2001")
    write_entry(tmp_path, f"{data['pid']}.json", data)

    assert await SessionRegistry(tmp_path, ProcessCheck()).list() == []


async def test_an_unknown_peer_protocol_names_the_field(tmp_path):
    write_entry(tmp_path, "7.json", entry(peerProtocol=2))

    with pytest.raises(SessionFormatError) as raised:
        await SessionRegistry(tmp_path, ProcessCheck()).list()

    assert "peerProtocol" in raised.value.reason
    assert raised.value.source == tmp_path / "7.json"


async def test_find_takes_name_short_id_or_full_id_and_lists_names_on_a_miss(tmp_path):
    write_entry(tmp_path, f"{entry()['pid']}.json", entry())
    registry = SessionRegistry(tmp_path, ProcessCheck())

    for ref in ("s1-60", "025775a3", "025775a3-0000-4000-8000-000000000001"):
        assert (await registry.find(ref)).name == "s1-60"
    with pytest.raises(LookupError, match="s1-60"):
        await registry.find("nope")


async def test_a_session_is_alive_when_local_time_differs_from_utc(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "Pacific/Kiritimati")
    write_entry(tmp_path, "1.json", entry())

    assert len(await SessionRegistry(tmp_path, ProcessCheck()).list()) == 1
