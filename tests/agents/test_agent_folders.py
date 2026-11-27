from pathlib import Path

from claude_agent_sdk._internal.sessions import _canonicalize_path, _get_project_dir

from jarvis.agents.agent_folders import AgentFolders
from jarvis.sdk.session_files import SessionFiles

SESSION = "11111111-1111-4111-8111-111111111111"


def transcript(cwd: Path) -> None:
    folder = _get_project_dir(_canonicalize_path(str(cwd)))
    folder.mkdir(parents=True)
    (folder / f"{SESSION}.jsonl").write_text("{}\n")


def test_a_session_found_only_under_the_legacy_folder_works_there(tmp_path: Path):
    run, legacy = tmp_path / "run", tmp_path / "root"
    run.mkdir()
    legacy.mkdir()
    folders = AgentFolders(run, legacy)
    assert folders.of(None) == folders.of(SESSION) == run
    transcript(legacy)
    assert SessionFiles(legacy).has(SESSION)
    assert folders.of(SESSION) == legacy
    transcript(run)
    assert folders.of(SESSION) == run
    SessionFiles(legacy).delete(SESSION)
    SessionFiles(run).delete(SESSION)
