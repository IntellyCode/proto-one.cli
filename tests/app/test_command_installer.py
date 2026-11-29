from pathlib import Path

import pytest

from jarvis.app.command_installer import MARKER, CommandInstaller


def test_the_launcher_runs_this_project_with_every_argument(tmp_path: Path):
    target = tmp_path / "bin" / "jarvis"
    line = CommandInstaller(tmp_path / "repo").install(target)
    text = target.read_text()
    assert text.splitlines()[1] == MARKER
    assert f'exec uv run --project "{(tmp_path / "repo").resolve()}" jarvis "$@"' in text
    assert target.stat().st_mode & 0o777 == 0o755
    assert str(target) in line


def test_an_earlier_launcher_is_replaced(tmp_path: Path):
    target = tmp_path / "jarvis"
    CommandInstaller(tmp_path / "old").install(target)
    CommandInstaller(tmp_path / "new").install(target)
    assert str((tmp_path / "new").resolve()) in target.read_text()


def test_another_program_at_the_path_is_left_alone(tmp_path: Path):
    target = tmp_path / "jarvis"
    target.write_text("#!/bin/sh\necho mine\n")
    with pytest.raises(FileExistsError):
        CommandInstaller(tmp_path).install(target)
    assert target.read_text() == "#!/bin/sh\necho mine\n"
