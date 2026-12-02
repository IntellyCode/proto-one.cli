import os
import time
from pathlib import Path

from jarvis.app.log_retention import DAY_S, LogRetention

LIVE = frozenset({"jarvis.log", "debug.log", "native.log"})


def make(folder: Path, name: str, size: int, age_days: float) -> Path:
    path = folder / name
    path.write_bytes(b"x" * size)
    stamp = time.time() - age_days * DAY_S
    os.utime(path, (stamp, stamp))
    return path


def test_a_file_older_than_keep_days_is_deleted_and_a_live_file_is_kept(tmp_path):
    old = make(tmp_path, "debug.2026-11-01.log", 10, age_days=20)
    live = make(tmp_path, "debug.log", 10, age_days=20)
    recent = make(tmp_path, "jarvis.2026-12-01.log", 10, age_days=1)
    LogRetention(tmp_path, keep_days=14, max_total_mb=1, live_names=LIVE).sweep()
    assert not old.exists()
    assert live.exists()
    assert recent.exists()


def test_the_oldest_files_are_deleted_until_the_folder_fits_its_budget(tmp_path):
    mb = 1024**2
    oldest = make(tmp_path, "a.log", mb, age_days=3)
    middle = make(tmp_path, "b.log", mb, age_days=2)
    newest = make(tmp_path, "c.log", mb, age_days=1)
    live = make(tmp_path, "jarvis.log", mb, age_days=4)
    LogRetention(tmp_path, keep_days=14, max_total_mb=3, live_names=LIVE).sweep()
    assert not oldest.exists()
    assert live.exists()
    assert middle.exists()
    assert newest.exists()


def test_the_live_files_stay_when_the_budget_is_exceeded_by_them_alone(tmp_path):
    mb = 1024**2
    live = make(tmp_path, "jarvis.log", 2 * mb, age_days=1)
    other = make(tmp_path, "x.log", mb, age_days=2)
    LogRetention(tmp_path, keep_days=14, max_total_mb=1, live_names=LIVE).sweep()
    assert live.exists()
    assert not other.exists()
