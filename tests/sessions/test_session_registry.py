import pytest

from jarvis.sessions.process_check import ProcessCheck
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


async def test_list_holds_the_owners_clients_and_no_agent_sdk_launch(tmp_path):
    entrypoints = ["cli", "claude-vscode", "sdk-py", "sdk-py-jarvis"]
    for number, entrypoint in enumerate(entrypoints):
        write_entry(tmp_path, f"{number}.json", entry(sessionId=entrypoint, entrypoint=entrypoint))

    sessions = await SessionRegistry(tmp_path, ProcessCheck()).list()

    assert sorted(s.session_id for s in sessions) == ["claude-vscode", "cli"]


async def test_an_unknown_kind_is_skipped_without_a_fault(tmp_path):
    write_entry(tmp_path, f"{entry()['pid']}.json", entry(kind="daemon-worker"))
    registry = SessionRegistry(tmp_path, ProcessCheck())

    assert await registry.list() == []
    assert registry.faults == []


async def test_a_pid_with_another_start_time_is_dead(tmp_path):
    data = entry(procStart="Mon Jan  1 00:00:00 2001")
    write_entry(tmp_path, f"{data['pid']}.json", data)

    assert await SessionRegistry(tmp_path, ProcessCheck()).list() == []


async def test_an_unknown_status_lists_the_session_as_working_without_a_fault(tmp_path):
    write_entry(tmp_path, f"{entry()['pid']}.json", entry(status="shell"))
    registry = SessionRegistry(tmp_path, ProcessCheck())

    sessions = await registry.list()

    assert [s.status for s in sessions] == ["shell"]
    assert registry.faults == []


async def test_one_malformed_file_leaves_the_other_sessions_listed(tmp_path):
    write_entry(tmp_path, f"{entry()['pid']}.json", entry())
    write_entry(tmp_path, "7.json", entry(peerProtocol=2))
    (tmp_path / "8.json").write_text("{")
    registry = SessionRegistry(tmp_path, ProcessCheck())

    sessions = await registry.list()

    assert [s.name for s in sessions] == ["s1-60"]
    assert [f.source for f in registry.faults] == [tmp_path / "7.json", tmp_path / "8.json"]
    assert "peerProtocol" in registry.faults[0].reason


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
