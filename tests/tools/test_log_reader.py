import os
from pathlib import Path

from tools.log_reader import LogReader


def _line(second: int, level: str, message: str) -> str:
    return f"2026-12-02 10:00:{second:02d}.000 | {level:<8} | jarvis.x:f:1 - {message}\n"


def _write(path: Path, *lines: str, mtime: float) -> None:
    path.write_text("".join(lines), encoding="utf-8")
    os.utime(path, (mtime, mtime))


def test_read_run_takes_the_newest_run_of_the_debug_record(tmp_path: Path):
    _write(
        tmp_path / "debug.2026-12-01_09-00-00_000000.log",
        _line(1, "INFO", "Jarvis starting: run=R-OLD pid=1 data_dir=d debug=on"),
        _line(2, "DEBUG", "Turn state idle -> listening"),
        mtime=100.0,
    )
    _write(
        tmp_path / "debug.log",
        _line(3, "INFO", "Jarvis starting: run=R-NEW pid=2 data_dir=d debug=on"),
        _line(4, "DEBUG", "Turn state listening -> thinking"),
        _line(5, "DEBUG", "Event: type=ToolCalled name='send_mail' call_id='C-1' args=[1]"),
        mtime=200.0,
    )
    _write(tmp_path / "jarvis.log", _line(3, "INFO", "Jarvis starting: run=R-NEW"), mtime=50.0)

    events = LogReader().read_run(tmp_path)

    assert [event.kind for event in events] == ["starting", "transition", "event"]
    assert events[1].value == "thinking" and events[1].previous == "listening"
    assert events[2].fields == {
        "type": "ToolCalled",
        "name": "'send_mail'",
        "call_id": "'C-1'",
        "args": "[1]",
    }


def test_read_run_falls_back_to_the_health_log(tmp_path: Path):
    _write(
        tmp_path / "jarvis.log",
        _line(1, "INFO", "Jarvis starting: run=R-1 pid=1 data_dir=d debug=off"),
        _line(2, "INFO", "Jarvis stopped"),
        mtime=300.0,
    )

    assert [event.kind for event in LogReader().read_run(tmp_path)] == ["starting", "stopped"]
