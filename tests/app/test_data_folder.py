import shutil
from pathlib import Path

from jarvis.app.data_folder import DataFolder
from jarvis.config import JarvisConfig


def test_pending_names_each_step_an_earlier_install_still_needs(
    config: JarvisConfig, migrated_database: Path
):
    data = config.paths.data_dir
    folder = DataFolder(config)
    assert folder.pending() == ["folders"]
    folder.create()
    assert folder.pending() == []
    shutil.copy(migrated_database, data / "jarvis.db")
    assert folder.pending() == ["backup", "memory seed"]
    folder.backup()
    (data / "memory" / "MEMORY.md").write_text("# Memory\n")
    assert folder.pending() == []


def test_an_empty_memory_file_counts_as_absent(config: JarvisConfig, migrated_database: Path):
    folder = DataFolder(config)
    folder.create()
    shutil.copy(migrated_database, config.paths.data_dir / "jarvis.db")
    (config.paths.data_dir / "memory" / "MEMORY.md").write_text("")
    assert folder.seed_pending()
