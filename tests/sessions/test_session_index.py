import json
import os
from pathlib import Path

from jarvis.sessions.session_index import SessionIndex


def _write(projects: Path, folder: str, name: str, lines: list, mtime: int) -> None:
    directory = projects / folder
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.jsonl"
    path.write_text("\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines) + "\n")
    os.utime(path, (mtime, mtime))


def _assistant(text: str, cwd: str = "/work/site") -> dict:
    return {
        "entrypoint": "cli",
        "type": "assistant",
        "cwd": cwd,
        "message": {
            "content": [{"type": "thinking", "thinking": "x"}, {"type": "text", "text": text}]
        },
    }


def _tree(tmp_path: Path) -> Path:
    projects = tmp_path / "projects"
    _write(
        projects, "-work-site", "old",
        [
            {"type": "ai-title", "aiTitle": "First title"},
            {"type": "ai-title", "aiTitle": "Newest title"},
            {"type": "last-prompt", "lastPrompt": "fix the header"},
            _assistant("early reply"),
            "{broken json",
            _assistant("latest reply"),
        ],
        1000,
    )  # fmt: skip
    _write(projects, "-work-api", "new", [_assistant("api reply", "/work/api")], 2000)
    mid = {"type": "user", "cwd": "/work/site", "entrypoint": "cli"}
    _write(projects, "-work-site", "mid", [mid], 1500)
    return projects


def test_recent_lists_newest_first_with_every_field(tmp_path: Path):
    found = SessionIndex(_tree(tmp_path)).recent(None, 10)

    assert [s.session_id for s in found] == ["new", "mid", "old"]
    old = found[2]
    assert (old.title, old.folder, old.last_prompt, old.last_reply) == (
        "Newest title", "/work/site", "fix the header", "latest reply",
    )  # fmt: skip


def test_recent_filters_by_folder_and_bounds_the_count(tmp_path: Path):
    index = SessionIndex(_tree(tmp_path))

    assert [s.session_id for s in index.recent("/work/site", 10)] == ["mid", "old"]
    assert [s.session_id for s in index.recent(None, 2)] == ["new", "mid"]
    assert index.recent("/work/none", 10) == []


def test_a_session_without_title_or_prompt_has_empty_fields(tmp_path: Path):
    mid = SessionIndex(_tree(tmp_path)).recent("/work/site", 10)[0]

    assert (mid.title, mid.last_prompt, mid.last_reply) == ("", "", "")


def test_recent_holds_client_sessions_and_fills_the_count_from_further_down(tmp_path: Path):
    projects = _tree(tmp_path)
    for name, entrypoint, mtime in (
        ("jarvis", "sdk-py-jarvis", 5000),
        ("other", "sdk-py", 4000),
    ):
        _write(
            projects, "-work-api", name,
            [{"type": "user", "cwd": "/work/api", "entrypoint": entrypoint}], mtime,
        )  # fmt: skip

    found = SessionIndex(projects).recent(None, 2)

    assert [s.session_id for s in found] == ["new", "mid"]


def test_recent_holds_an_editor_session(tmp_path: Path):
    projects = _tree(tmp_path)
    _write(
        projects, "-work-api", "editor",
        [{"type": "user", "cwd": "/work/api", "entrypoint": "claude-vscode"}], 9000,
    )  # fmt: skip

    found = SessionIndex(projects).recent(None, 1)

    assert [s.session_id for s in found] == ["editor"]
